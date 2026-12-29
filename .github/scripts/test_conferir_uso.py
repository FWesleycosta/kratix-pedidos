"""Testes do conferir_uso.py: python -m unittest discover .github/scripts"""

import contextlib
import io
import pathlib
import shutil
import tempfile
import unittest

import yaml

from conferir_uso import (
    conferir_compartilhamento,
    conferir_servico_apagado,
    conferir_uso,
    main,
    membros,
)
from test_pedidos import PastaDePedidos, pedido


def bucket(nome, time, com=None):
    spec = {"time": time}
    if com is not None:
        spec["compartilhadoCom"] = com
    return {"kind": "Bucket", "metadata": {"name": nome}, "spec": spec}


def banco(nome, time):
    return {"kind": "postgresql", "metadata": {"name": nome}, "spec": {"teamId": time}}


def servico(nome, time, *usa):
    itens = [{"tipo": t, "nome": n, "acesso": "somente-leitura"} for t, n in usa]
    return {"kind": "Servico", "metadata": {"name": nome}, "spec": {"time": time, "usa": itens}}


def docs(*lista):
    return [(f"{d['metadata']['name']}.yaml", d) for d in lista]


class Uso(unittest.TestCase):
    def test_recurso_do_time_passa(self):
        self.assertEqual(
            conferir_uso(docs(bucket("vendas-a", "vendas"), servico("loja", "vendas", ("bucket", "vendas-a")))),
            [],
        )

    def test_recurso_sem_pedido_falha(self):
        [erro] = conferir_uso(docs(servico("loja", "vendas", ("bucket", "vendas-a"))))
        self.assertIn("não tem pedido", erro)

    def test_bucket_de_outro_time_so_compartilhado(self):
        usa = servico("loja", "vendas", ("bucket", "plat-a"))
        [erro] = conferir_uso(docs(bucket("plat-a", "plataforma"), usa))
        self.assertIn("não o compartilha com o time vendas", erro)
        self.assertEqual(conferir_uso(docs(bucket("plat-a", "plataforma", ["vendas"]), usa)), [])

    def test_banco_de_outro_time_nunca(self):
        usa = servico("loja", "vendas", ("banco", "plat-db"))
        [erro] = conferir_uso(docs(banco("plat-db", "plataforma"), usa))
        self.assertIn("Banco é sempre do time do serviço", erro)

    def test_tipo_sem_suporte(self):
        [erro] = conferir_uso(docs(servico("loja", "vendas", ("fila", "x"))))
        self.assertIn("sem suporte", erro)


class Compartilhamento(unittest.TestCase):
    times = {"plataforma": {"ana"}, "vendas": {"bia"}}

    def conferir(self, base, head, *pessoas):
        return conferir_compartilhamento(docs(*head), docs(*base), self.times, list(pessoas))

    def test_sem_mudanca_nao_confere(self):
        b = bucket("plat-a", "plataforma", ["vendas"])
        self.assertEqual(self.conferir([b], [b], "bia"), [])

    def test_autor_ou_aprovador_do_time_dono(self):
        antes, depois = bucket("plat-a", "plataforma"), bucket("plat-a", "plataforma", ["vendas"])
        self.assertEqual(self.conferir([antes], [depois], "Ana"), [])
        self.assertEqual(self.conferir([antes], [depois], "bia", "ana"), [])
        [erro] = self.conferir([antes], [depois], "bia")
        self.assertIn("só o time plataforma", erro)

    def test_bucket_novo_ja_compartilhado(self):
        [erro] = self.conferir([], [bucket("plat-a", "plataforma", ["vendas"])], "bia")
        self.assertIn("só o time plataforma", erro)
        self.assertEqual(self.conferir([], [bucket("plat-b", "plataforma")], "bia"), [])

    def test_sem_catalogo_falha_so_quando_muda(self):
        antes, depois = bucket("plat-a", "plataforma"), bucket("plat-a", "plataforma", ["vendas"])
        [erro] = conferir_compartilhamento(docs(depois), docs(antes), None, ["ana"])
        self.assertIn("não leu os times", erro)


class ServicoApagado(unittest.TestCase):
    loja = servico("loja", "vendas")

    def banco_da_loja(self):
        pedido = banco("loja-db", "vendas")
        pedido["spec"]["namespace"] = "app-loja"
        return pedido

    def conferir(self, base, head):
        return conferir_servico_apagado(docs(*head), docs(*base))

    def test_apagar_servico_com_banco_falha(self):
        db = self.banco_da_loja()
        [erro] = self.conferir([self.loja, db], [db])
        self.assertIn("apaga o serviço loja, e o banco loja-db", erro)

    def test_apagar_os_dois_no_mesmo_pr_falha(self):
        [erro] = self.conferir([self.loja, self.banco_da_loja()], [])
        self.assertIn("num PR só dele", erro)

    def test_renomear_servico_com_banco_falha(self):
        db = self.banco_da_loja()
        [erro] = self.conferir([self.loja, db], [servico("loja2", "vendas"), db])
        self.assertIn("apaga o serviço loja,", erro)

    def test_apagar_servico_sem_banco_passa(self):
        outro = servico("frete", "vendas")
        db = self.banco_da_loja()
        self.assertEqual(self.conferir([self.loja, outro, db], [self.loja, db]), [])

    def test_apagar_so_o_banco_passa(self):
        self.assertEqual(self.conferir([self.loja, self.banco_da_loja()], [self.loja]), [])


class Membros(unittest.TestCase):
    def test_le_user_e_group(self):
        entidades = [
            {"kind": "User", "metadata": {"name": "Ana"}, "spec": {"memberOf": ["plataforma", "group:default/vendas"]}},
            {"kind": "Group", "metadata": {"name": "pagamentos"}, "spec": {"members": ["user:default/caio"]}},
        ]
        with tempfile.TemporaryDirectory() as pasta:
            arquivo = pathlib.Path(pasta) / "entities.yaml"
            arquivo.write_text(yaml.safe_dump_all(entidades), encoding="utf-8")
            self.assertEqual(
                membros(arquivo),
                {"plataforma": {"ana"}, "vendas": {"ana"}, "pagamentos": {"caio"}},
            )


class Execucao(PastaDePedidos):
    """O main inteiro, com o leitor e as regras ligados."""

    def rodar(self, *argumentos):
        saida = io.StringIO()
        with contextlib.redirect_stdout(saida):
            codigo = main([str(self.raiz), *argumentos])
        return codigo, saida.getvalue()

    def test_pasta_no_padrao_passa(self):
        self.assertEqual(self.rodar()[0], 0)

    def test_arquivo_fora_do_lugar_falha(self):
        self.gravar("pedidos/x/servico-loja.yaml", pedido("Servico", "loja"))
        codigo, saida = self.rodar()
        self.assertEqual(codigo, 1)
        self.assertIn("::error::pedidos/pedidos/x: pasta não aceita", saida)

    def test_apagar_servico_e_banco_que_estava_com_nome_errado(self):
        db = pedido("postgresql", "loja-db")
        db["spec"]["namespace"] = "app-loja"
        novos = [
            self.gravar("pedidos/banco.yaml", db),
            self.gravar("pedidos/servico-loja.yaml", pedido("Servico", "loja")),
        ]
        base = self.raiz.parent / "base" / "pedidos"
        shutil.copytree(self.raiz, base)
        for arquivo in novos:
            arquivo.unlink()
        codigo, saida = self.rodar("--base", str(base))
        self.assertEqual(codigo, 1)
        self.assertIn("apaga o serviço loja, e o banco loja-db", saida)


class QuemPede(PastaDePedidos):
    """Regras 5 e 6, pelo main: ana é da plataforma, bia de vendas, caio de compras."""

    def setUp(self):
        super().setUp()
        self.base = self.raiz.parent / "base" / "pedidos"
        self.entidades = self.raiz.parent / "entities.yaml"
        times = {"plataforma": ["Ana"], "vendas": ["bia"], "compras": ["caio"], "pagamentos": []}
        grupos = [
            {"kind": "Group", "metadata": {"name": time}, "spec": {"members": pessoas}}
            for time, pessoas in times.items()
        ]
        self.entidades.write_text(yaml.safe_dump_all(grupos), encoding="utf-8")

    def na_base(self):
        """O que está gravado até aqui passa a ser a main."""
        shutil.copytree(self.raiz, self.base)

    def conferir(self, autor, aprovadores="", entidades=True):
        saida = io.StringIO()
        argumentos = [str(self.raiz), "--base", str(self.base), "--autor", autor, "--aprovadores", aprovadores]
        if entidades:
            argumentos += ["--entidades", str(self.entidades)]
        with contextlib.redirect_stdout(saida):
            codigo = main(argumentos)
        self.assertEqual(codigo, 1 if "::error::" in saida.getvalue() else 0)
        return saida.getvalue()

    def passa(self, autor, aprovadores=""):
        self.assertNotIn("::error::", self.conferir(autor, aprovadores))

    def falha(self, texto, autor, aprovadores=""):
        self.assertIn(texto, self.conferir(autor, aprovadores))

    def test_criar_e_do_time_ou_da_plataforma(self):
        for kind, arquivo in (
            ("Servico", "servico-loja.yaml"),
            ("Bucket", "bucket-loja.yaml"),
            ("postgresql", "loja.yaml"),
        ):
            with self.subTest(kind):
                shutil.rmtree(self.base, ignore_errors=True)
                self.na_base()
                novo = self.gravar(f"pedidos/{arquivo}", pedido(kind, "loja", "vendas"))
                self.passa("BIA")
                self.passa("ana")
                self.passa("caio", "x,Bia")
                self.falha("é do time vendas", "caio")
                self.falha("é do time vendas", "", "caio")
                novo.unlink()

    def test_sem_autor_valido_so_a_aprovacao_libera(self):
        self.na_base()
        self.gravar("pedidos/servico-loja.yaml", pedido("Servico", "loja", "vendas"))
        self.falha("é do time vendas", "")
        self.passa("", "bia")

    def test_time_sem_pessoas_ou_fora_do_catalogo_e_da_plataforma(self):
        self.na_base()
        for time in ("pagamentos", "fantasma"):
            self.gravar("pedidos/servico-loja.yaml", pedido("Servico", "loja", time))
            self.falha(f"é do time {time}", "bia")
            self.passa("ana")

    def test_trocar_o_time_pede_os_dois(self):
        self.gravar("pedidos/bucket-loja.yaml", pedido("Bucket", "loja", "vendas"))
        self.na_base()
        self.gravar("pedidos/bucket-loja.yaml", pedido("Bucket", "loja", "compras"))
        self.falha("é do time vendas", "caio")
        self.falha("é do time compras", "bia")
        self.passa("caio", "bia")
        self.passa("ana")

    def test_apagar_e_renomear(self):
        antigo = self.gravar("pedidos/servico-loja.yaml", pedido("Servico", "loja", "vendas"))
        self.na_base()
        antigo.unlink()
        self.falha("servico-loja.yaml: este pedido é do time vendas", "caio")
        self.passa("bia")
        self.gravar("pedidos/servico-loja2.yaml", pedido("Servico", "loja2", "compras"))
        self.falha("servico-loja.yaml: este pedido é do time vendas", "caio")

    def test_comentario_conta_como_mudanca(self):
        arquivo = self.gravar("pedidos/servico-loja.yaml", pedido("Servico", "loja", "vendas"))
        self.na_base()
        arquivo.write_bytes(arquivo.read_bytes() + b"# nota\n")
        self.falha("é do time vendas", "caio")
        self.passa("bia")

    def test_sem_mudar_pedido_nao_pede_ninguem(self):
        self.gravar("pedidos/servico-loja.yaml", pedido("Servico", "loja", "vendas"))
        self.na_base()
        self.passa("")
        self.assertNotIn("::error::", self.conferir("", entidades=False))

    def test_sem_catalogo_falha(self):
        self.na_base()
        self.gravar("pedidos/servico-loja.yaml", pedido("Servico", "loja", "vendas"))
        self.assertIn("não leu os times", self.conferir("ana", entidades=False))

    def com_solicitante(self, solicitante):
        doc = pedido("Servico", "loja", "vendas")
        doc["metadata"].setdefault("annotations", {})["trilha.io/solicitante"] = solicitante
        self.gravar("pedidos/servico-loja.yaml", doc)

    def test_solicitante_e_o_autor_ou_quem_aprovou(self):
        self.na_base()
        self.com_solicitante("user:default/Bia")
        self.passa("bia")
        self.passa("ana", "bia")
        self.falha("trilha.io/solicitante é user:default/Bia", "ana")
        self.com_solicitante("group:default/bia")
        self.falha("trilha.io/solicitante é group:default/bia", "bia")

    def test_solicitante_antigo_continua(self):
        self.com_solicitante("user:default/bia")
        self.na_base()
        arquivo = self.raiz / "pedidos/servico-loja.yaml"
        arquivo.write_bytes(arquivo.read_bytes() + b"# nota\n")
        self.passa("ana")
        self.com_solicitante("user:default/caio")
        self.falha("trilha.io/solicitante é user:default/caio", "ana")


if __name__ == "__main__":
    unittest.main()

"""Testes do conferir_uso.py: python -m unittest discover .github/scripts"""

import pathlib
import tempfile
import unittest

import yaml

from conferir_uso import (
    conferir_compartilhamento,
    conferir_servico_apagado,
    conferir_uso,
    membros,
)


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


if __name__ == "__main__":
    unittest.main()

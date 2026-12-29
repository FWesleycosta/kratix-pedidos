"""Testes do conferir_catalogo.py: python -m unittest discover .github/scripts"""

import contextlib
import io
import pathlib
import tempfile
import unittest

import yaml

from conferir_catalogo import conferir_catalogo, main, times_e_sistemas
from test_pedidos import pedido

ENTIDADES = [
    {"kind": "Group", "metadata": {"name": "vendas"}, "spec": {"type": "team"}},
    {"kind": "Group", "metadata": {"name": "gestao"}, "spec": {"type": "papel"}},
    {"kind": "System", "metadata": {"name": "portal"}},
]


class Regras(unittest.TestCase):
    def conferir(self, doc):
        return conferir_catalogo([("a.yaml", doc)], {"vendas"}, {"portal"})

    def test_pedido_certo_passa(self):
        doc = pedido("Bucket", "vendas-a")
        doc["spec"]["sistema"] = "portal"
        self.assertEqual(self.conferir(doc), [])

    def test_namespace_do_time_nao_tem_sistema(self):
        self.assertEqual(self.conferir(pedido("TeamNamespace", "vendas")), [])

    def test_time_que_nao_existe(self):
        [erro] = self.conferir(pedido("Servico", "loja", "fantasma"))
        self.assertIn("o time 'fantasma' não existe", erro)

    def test_sistema_que_nao_existe(self):
        servico = pedido("Servico", "loja")
        servico["spec"]["sistema"] = "fantasma"
        banco = pedido("postgresql", "loja-db")
        banco["metadata"]["annotations"] = {"trilha.io/sistema": "fantasma"}
        for doc in (servico, banco):
            with self.subTest(doc["kind"]):
                [erro] = self.conferir(doc)
                self.assertIn("o sistema 'fantasma' não existe", erro)

    def test_rotulo_de_outro_time(self):
        doc = pedido("Servico", "loja")
        doc["metadata"]["labels"]["trilha.io/time"] = "plataforma"
        [erro] = self.conferir(doc)
        self.assertIn("rótulo trilha.io/time é 'plataforma'", erro)


class Execucao(unittest.TestCase):
    def setUp(self):
        pasta = tempfile.TemporaryDirectory()
        self.addCleanup(pasta.cleanup)
        self.pasta = pathlib.Path(pasta.name)
        self.entidades = self.pasta / "entities.yaml"
        self.entidades.write_text(yaml.safe_dump_all(ENTIDADES), encoding="utf-8")

    def pedidos(self, lugar, *docs):
        raiz = self.pasta / lugar / "pedidos"
        (raiz / "pedidos").mkdir(parents=True)
        (raiz / "pedidos/.gitkeep").touch()
        for doc in docs:
            nome = f"bucket-{doc['metadata']['name']}.yaml"
            (raiz / "pedidos" / nome).write_text(yaml.safe_dump(doc), encoding="utf-8")
        return str(raiz)

    def rodar(self, *argumentos):
        saida = io.StringIO()
        with contextlib.redirect_stdout(saida):
            codigo = main([*argumentos, "--entidades", str(self.entidades)])
        return codigo, saida.getvalue()

    def test_grupo_de_papel_nao_e_time(self):
        self.assertEqual(times_e_sistemas(self.entidades), ({"vendas"}, {"portal"}))

    def test_confere_e_diz_quantos(self):
        codigo, saida = self.rodar(self.pedidos("pr", pedido("Bucket", "vendas-a")))
        self.assertEqual(codigo, 0)
        self.assertIn("1 pedidos conferidos", saida)

    def test_nenhum_pedido_falha(self):
        codigo, saida = self.rodar(self.pedidos("pr"), "--base", self.pedidos("base"))
        self.assertEqual(codigo, 1)
        self.assertIn("nenhum pedido para conferir", saida)

    def test_apagar_o_ultimo_pedido_passa(self):
        base = self.pedidos("base", pedido("Bucket", "vendas-a"))
        self.assertEqual(self.rodar(self.pedidos("pr"), "--base", base)[0], 0)

    def test_fora_do_lugar_falha(self):
        raiz = self.pedidos("pr", pedido("Bucket", "vendas-a"))
        (pathlib.Path(raiz) / "x.json").write_text("{}", encoding="utf-8")
        self.assertEqual(self.rodar(raiz)[0], 1)


if __name__ == "__main__":
    unittest.main()

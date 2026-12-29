"""Testes do pedidos.py: python -m unittest discover .github/scripts"""

import contextlib
import io
import pathlib
import tempfile
import unittest

import yaml

from pedidos import TIPOS, encerrar, ler, ler_base, time_de


def pedido(kind, nome, time="vendas"):
    tipo = TIPOS[kind]
    return {
        "apiVersion": tipo.api,
        "kind": kind,
        "metadata": {"name": nome, "namespace": "pedidos", "labels": {"trilha.io/time": time}},
        "spec": {tipo.campo_do_time: time},
    }


class PastaDePedidos(unittest.TestCase):
    """Uma pasta pedidos/ de verdade, com um bucket válido."""

    def setUp(self):
        pasta = tempfile.TemporaryDirectory()
        self.addCleanup(pasta.cleanup)
        self.raiz = pathlib.Path(pasta.name) / "pedidos"
        self.gravar("default/.gitkeep", "")
        self.gravar("pedidos/bucket-vendas-a.yaml", pedido("Bucket", "vendas-a"))

    def gravar(self, caminho, conteudo):
        arquivo = self.raiz / caminho
        arquivo.parent.mkdir(parents=True, exist_ok=True)
        if not isinstance(conteudo, str):
            conteudo = yaml.safe_dump(conteudo)
        arquivo.write_text(conteudo, encoding="utf-8")
        return arquivo

    def recusa(self, trecho):
        """Um só erro, e o bucket válido continua lido."""
        docs, erros = ler(self.raiz)
        self.assertEqual(len(erros), 1, erros)
        self.assertIn(trecho, erros[0])
        self.assertEqual([a for a, _ in docs], ["pedidos/pedidos/bucket-vendas-a.yaml"])


class Aceita(PastaDePedidos):
    def test_os_cinco_tipos_com_o_time_de_cada_um(self):
        self.gravar("pedidos/servico-loja.yaml", pedido("Servico", "loja"))
        self.gravar("pedidos/loja-db.yaml", pedido("postgresql", "loja-db"))
        self.gravar("pedidos/team-vendas.yaml", pedido("TeamNamespace", "vendas"))
        self.gravar("pedidos/repositorio-loja.yaml", pedido("Repositorio", "loja"))
        docs, erros = ler(self.raiz)
        self.assertEqual(erros, [])
        self.assertEqual({d["kind"] for _, d in docs}, set(TIPOS))
        self.assertEqual({time_de(d) for _, d in docs}, {"vendas"})

    def test_comentario_e_separador_no_comeco(self):
        self.gravar("pedidos/servico-loja.yaml", "---\n# Loja\n" + yaml.safe_dump(pedido("Servico", "loja")))
        self.assertEqual(ler(self.raiz)[1], [])


class Recusa(PastaDePedidos):
    def test_subpasta(self):
        self.gravar("pedidos/x/servico-loja.yaml", pedido("Servico", "loja"))
        self.recusa("pedidos/pedidos/x: pasta não aceita")

    def test_outra_pasta_ao_lado(self):
        self.gravar("outra/servico-loja.yaml", pedido("Servico", "loja"))
        self.recusa("pedidos/outra: pasta não aceita")

    def test_arquivo_fora_da_pasta_dos_pedidos(self):
        for caminho in ("servico-loja.yaml", "default/servico-loja.yaml"):
            with self.subTest(caminho):
                arquivo = self.gravar(caminho, pedido("Servico", "loja"))
                self.recusa("não é aceito aqui")
                arquivo.unlink()

    def test_outra_extensao_que_o_argo_cd_le(self):
        for extensao in ("json", "yml", "jsonnet"):
            with self.subTest(extensao):
                arquivo = self.gravar(f"pedidos/servico-loja.{extensao}", "{}")
                self.recusa("não é aceito aqui")
                arquivo.unlink()

    def test_arquivo_que_muda_a_application(self):
        self.gravar(".argocd-source.yaml", "directory: {recurse: false}")
        self.recusa(".argocd-source.yaml: não é aceito aqui")

    def test_link_simbolico(self):
        fora = self.raiz.parent / "segredo.yaml"
        fora.write_text("senha: x", encoding="utf-8")
        (self.raiz / "pedidos/servico-loja.yaml").symlink_to(fora)
        self.recusa("servico-loja.yaml: é um link")

    def test_link_para_pasta(self):
        (self.raiz / "x").symlink_to(self.raiz / "pedidos", target_is_directory=True)
        self.recusa("pedidos/x: é um link")

    def test_submodulo(self):
        # No checkout sem submódulos, ele é uma pasta vazia.
        (self.raiz / "pedidos/x").mkdir()
        self.recusa("pedidos/pedidos/x: pasta não aceita")

    def test_submodulo_no_lugar_de_uma_pasta_aceita(self):
        (self.raiz / "default/.gitkeep").unlink()
        self.recusa("pedidos/default: é um submódulo")

    def test_gitmodules_no_repositorio(self):
        (self.raiz.parent / ".gitmodules").write_text("", encoding="utf-8")
        self.recusa(".gitmodules: submódulo não é aceito")

    def test_list(self):
        self.gravar(
            "pedidos/servico-loja.yaml",
            {"apiVersion": "v1", "kind": "List", "items": [pedido("Servico", "loja")]},
        )
        self.recusa("não é um pedido")

    def test_outra_api_ou_versao(self):
        for api in ("outra.api/v1alpha1", "platform.lab.local/v9"):
            with self.subTest(api):
                self.gravar("pedidos/servico-loja.yaml", {**pedido("Servico", "loja"), "apiVersion": api})
                self.recusa("o apiVersion de Servico é platform.lab.local/v1alpha1")

    def test_metadata_que_faz_o_cluster_apagar_ou_pular_o_pedido(self):
        casos = [
            ("annotations", {"helm.sh/hook": "x"}, "tire helm.sh/hook"),
            ("annotations", {"argocd.argoproj.io/hook": "PreSync"}, "tire argocd.argoproj.io/hook"),
            (
                "annotations",
                {"argocd.argoproj.io/sync-options": "Force=true,Replace=true"},
                "tire argocd.argoproj.io/sync-options",
            ),
            ("ownerReferences", [{"kind": "ConfigMap", "name": "x", "uid": "1"}], "tire de metadata: ownerReferences"),
            ("labels", {"app.kubernetes.io/instance": "outra"}, "tire app.kubernetes.io/instance"),
            ("labels", {"app.kubernetes.io/managed-by-x": "a"}, "tire app.kubernetes.io/managed-by-x"),
            ("namespace", "default", "precisa ser pedidos"),
        ]
        for campo, valor, trecho in casos:
            with self.subTest(trecho):
                doc = pedido("Servico", "loja")
                doc["metadata"][campo] = valor
                self.gravar("pedidos/servico-loja.yaml", doc)
                self.recusa(trecho)

    def test_labels_e_annotations_so_de_texto(self):
        for campo in ("labels", "annotations"):
            for valor in (None, "a", ["trilha.io/time"], {"trilha.io/time": 1}, {"trilha.io/time": None}):
                with self.subTest(f"{campo}: {valor}"):
                    doc = pedido("Servico", "loja")
                    doc["metadata"][campo] = valor
                    self.gravar("pedidos/servico-loja.yaml", doc)
                    self.recusa(f"metadata.{campo} é uma lista de nome")

    def test_dois_pedidos_no_arquivo(self):
        dois = yaml.safe_dump_all([pedido("Servico", "loja"), pedido("Servico", "frete")])
        self.gravar("pedidos/servico-loja.yaml", dois)
        self.recusa("a linha --- só é aceita")

    def test_segundo_documento_sem_separador(self):
        texto = yaml.safe_dump(pedido("Servico", "loja"))
        self.gravar("pedidos/servico-loja.yaml", f"{texto}...\n{texto}")
        self.recusa("YAML inválido")

    def test_separador_fora_da_primeira_linha_ou_com_texto(self):
        loja = yaml.safe_dump(pedido("Servico", "loja"))
        dentro = "  " + loja.replace("\n", "\n  ")
        for texto in (f"{loja}---x:\n{dentro}", f"---x:\n{dentro}\n{loja}", f"# Loja\n---\n{loja}"):
            with self.subTest(texto[:8]):
                self.gravar("pedidos/servico-loja.yaml", texto)
                self.recusa("só é aceita sozinha e na primeira linha")

    def test_yaml_que_o_cluster_le_de_outro_jeito(self):
        outro = "{time: plataforma}"
        casos = {
            "spec: {time: vendas, <<: %s}" % outro: "<< não é aceito",
            'spec: {time: vendas, "<<": %s}' % outro: "<< não é aceito",
            "spec: {time: vendas}\n!!binary c3BlYw==: %s" % outro: "tag (!)",
            "spec: {time: !!binary dmVuZGFz}": "tag (!)",
            "spec: {time: &a vendas, titulo: *a}": "âncora (&)",
            "spec: {time: vendas, ? [a] : b}": "nome de campo é um texto",
            "spec: {time: vendas, 1: b}": "nome de campo é um texto",
            "spec: {time: vendas}\nSpec: %s" % outro: "tire os campos Spec",
        }
        doc = pedido("Servico", "loja")
        del doc["spec"]
        for texto, trecho in casos.items():
            with self.subTest(texto):
                self.gravar("pedidos/servico-loja.yaml", yaml.safe_dump(doc) + texto)
                self.recusa(trecho)

    def test_juncao_que_troca_o_nome(self):
        texto = yaml.safe_dump(pedido("Bucket", "vendas-b")).replace(
            "  name: vendas-b\n", "  name: vendas-b\n  <<: {name: plataforma-vitrine}\n"
        )
        self.assertIn("<<", texto)
        self.gravar("pedidos/bucket-vendas-b.yaml", texto)
        self.recusa("<< não é aceito")

    def test_data_sem_aspas_e_texto_como_no_cluster(self):
        texto = yaml.safe_dump(pedido("Servico", "loja")).replace("\n  time: vendas\n", "\n  time: 2026-01-01\n")
        self.gravar("pedidos/servico-loja.yaml", texto)
        doc = ler(self.raiz)[0][1][1]
        self.assertEqual(doc["spec"]["time"], "2026-01-01")

    def test_bom_nao_esconde_o_separador(self):
        texto = yaml.safe_dump(pedido("Servico", "loja"))
        arquivo = self.gravar("pedidos/servico-loja.yaml", "")
        arquivo.write_bytes(b"\xef\xbb\xbf---x: 1\n" + texto.encode())
        self.recusa("só é aceita sozinha e na primeira linha")

    def test_outra_codificacao(self):
        arquivo = self.gravar("pedidos/servico-loja.yaml", "")
        arquivo.write_bytes(yaml.safe_dump(pedido("Servico", "loja")).encode("utf-16"))
        self.recusa("YAML inválido")

    def test_texto_que_faz_o_argo_cd_pular_o_arquivo(self):
        doc = pedido("Servico", "loja")
        marca = "+argocd:skip-file-rendering"
        em_campo = {**doc, "spec": {**doc["spec"], "titulo": f"a {marca} b"}}
        for texto in (f"# {marca}\n{yaml.safe_dump(doc)}", yaml.safe_dump(em_campo)):
            with self.subTest(texto[:10]):
                self.gravar("pedidos/servico-loja.yaml", texto)
                self.recusa(f"tire o texto {marca}")

    def test_nome_repetido_em_outro_arquivo(self):
        self.gravar("pedidos/bucket-outro.yaml", pedido("Bucket", "vendas-a", "plataforma"))
        self.recusa("fica em pedidos/pedidos/bucket-vendas-a.yaml")

    def test_campo_repetido(self):
        texto = yaml.safe_dump(pedido("Servico", "loja")) + "spec: {time: plataforma}\n"
        self.gravar("pedidos/servico-loja.yaml", texto)
        self.recusa("campo repetido: spec")

    def test_yaml_invalido_ou_sem_pedido(self):
        casos = {"a: [": "YAML inválido", "": "tem 0 documentos", "- a": "não é um pedido"}
        for texto, trecho in casos.items():
            with self.subTest(texto):
                self.gravar("pedidos/servico-loja.yaml", texto)
                self.recusa(trecho)

    def test_sem_metadata_spec_ou_nome(self):
        for campo in ("metadata", "spec"):
            with self.subTest(campo):
                self.gravar("pedidos/servico-loja.yaml", {**pedido("Servico", "loja"), campo: None})
                self.recusa("não é um pedido")
        self.gravar("pedidos/servico-loja.yaml", {**pedido("Servico", "loja"), "metadata": {"namespace": "pedidos"}})
        self.recusa("metadata.name")


class Pasta(unittest.TestCase):
    def test_sem_a_pasta(self):
        [erro] = ler(pathlib.Path("/nao-existe/pedidos"))[1]
        self.assertIn("não existe", erro)

    def test_submodulo_no_lugar_da_raiz(self):
        with tempfile.TemporaryDirectory() as vazia:
            [erro] = ler(pathlib.Path(vazia))[1]
        self.assertIn("é um submódulo", erro)


class Mensagens(PastaDePedidos):
    def test_quebra_de_linha_nao_vira_comando(self):
        saida = io.StringIO()
        with contextlib.redirect_stdout(saida):
            self.assertEqual(encerrar(["a\n::stop-commands::x"], ""), 1)
        self.assertEqual(saida.getvalue(), "::error::a%0A::stop-commands::x\n")

    def test_erro_na_base_so_avisa(self):
        self.gravar("pedidos/x.json", "{")
        saida = io.StringIO()
        with contextlib.redirect_stdout(saida):
            self.assertEqual(len(ler_base(self.raiz)), 1)
        self.assertIn("::warning::na main, pedidos/pedidos/x.json", saida.getvalue())

    def test_base_mantem_o_pedido_fora_do_padrao(self):
        self.gravar("pedidos/banco.yaml", pedido("postgresql", "loja-db"))
        self.gravar("pedidos/x/servico-loja.yml", pedido("Servico", "loja"))
        with contextlib.redirect_stdout(io.StringIO()):
            nomes = {d["metadata"]["name"] for _, d in ler_base(self.raiz)}
        self.assertEqual(nomes, {"vendas-a", "loja-db", "loja"})


if __name__ == "__main__":
    unittest.main()

"""Lê a pasta pedidos/ como o Argo CD a aplica: inteira, com as subpastas.

O que o Argo CD aplicaria sem um check ver (subpasta, .json, link, submódulo,
lista, segundo documento) vira erro, em vez de ficar de fora da conferência.
O nome fixo do arquivo faz dois pedidos do mesmo recurso baterem no Git, mesmo
em PRs diferentes.
"""

import pathlib
from typing import NamedTuple

import yaml

PASTA = "pedidos"
# A default existe só para guardar o .gitkeep.
PASTAS = (PASTA, "default")
CAMPOS = {"apiVersion", "kind", "metadata", "spec"}
# O que o metadata pode ter. Fora daqui, há campo e anotação (ownerReferences,
# helm.sh/hook, argocd.argoproj.io/...) que fazem o cluster apagar ou pular o pedido.
METADATA = {"name", "namespace", "labels", "annotations"}
CHAVES = {
    "labels": ("app.kubernetes.io/managed-by", "trilha.io/"),
    "annotations": ("backstage.io/", "trilha.io/"),
}
# Com este texto em qualquer ponto, até em comentário, o Argo CD pula o
# arquivo e, com o prune, apaga o que ele pedia.
PULAR = b"+argocd:skip-file-rendering"


class Tipo(NamedTuple):
    api: str
    prefixo: str  # do nome do arquivo
    campo_do_time: str


TIPOS = {
    "Servico": Tipo("platform.lab.local/v1alpha1", "servico-", "time"),
    "Bucket": Tipo("platform.lab.local/v1alpha1", "bucket-", "time"),
    "TeamNamespace": Tipo("platform.lab.local/v1alpha1", "team-", "team"),
    "Repositorio": Tipo("platform.lab.local/v1alpha1", "repositorio-", "time"),
    "postgresql": Tipo("marketplace.kratix.io/v1alpha2", "", "teamId"),
}


class Leitor(yaml.SafeLoader):
    """Recusa o YAML que o PyYAML e o cluster leem de jeitos diferentes.

    Campo repetido e junção (<<) mudam de vencedor; tag explícita, como
    !!binary, e data sem aspas mudam o valor.
    """

    # Sem o tipo data: no cluster, 2026-1-1 é texto.
    yaml_implicit_resolvers = {
        letra: [(tag, regra) for tag, regra in regras if tag != "tag:yaml.org,2002:timestamp"]
        for letra, regras in yaml.SafeLoader.yaml_implicit_resolvers.items()
    }

    def compose_node(self, parent, index):
        evento = self.peek_event()
        if getattr(evento, "tag", None) or getattr(evento, "anchor", None):
            raise yaml.composer.ComposerError(
                None, None, "tag (!), âncora (&) e referência (*) não são aceitas", evento.start_mark
            )
        return super().compose_node(parent, index)

    def construct_mapping(self, node, deep=False):
        vistas = set()
        for chave, _ in node.value:
            motivo = None
            if chave.value == "<<" or chave.tag != "tag:yaml.org,2002:str":
                motivo = "todo nome de campo é um texto simples, e << não é aceito"
            elif chave.value in vistas:
                motivo = f"campo repetido: {chave.value}"
            if motivo:
                raise yaml.constructor.ConstructorError(None, None, motivo, chave.start_mark)
            vistas.add(chave.value)
        return super().construct_mapping(node, deep)


def nome_de(doc: dict) -> str:
    return str((doc.get("metadata") or {}).get("name", ""))


def time_de(doc: dict) -> str:
    """O time dono, no campo que o contrato de cada tipo usa."""
    return str((doc.get("spec") or {}).get(TIPOS[doc["kind"]].campo_do_time) or "")


def _ler_yaml(conteudo: bytes) -> list:
    if PULAR in conteudo:
        raise ValueError(f"tire o texto {PULAR.decode()}, que faz o Argo CD apagar o pedido")
    texto = conteudo.decode("utf-8-sig")
    primeira, *outras = texto.split("\n")
    # O cluster separa documentos em toda linha que começa por ---.
    if primeira.rstrip() == "---":
        primeira = ""
    if any(linha.startswith("---") for linha in (primeira, *outras)):
        raise ValueError("a linha --- só é aceita sozinha e na primeira linha do arquivo")
    return list(yaml.load_all(texto, Loader=Leitor))


def _tem_formato_de_pedido(doc) -> bool:
    return (
        isinstance(doc, dict)
        and isinstance(doc.get("kind"), str)
        and doc["kind"] in TIPOS
        and isinstance(doc.get("metadata"), dict)
        and isinstance(doc.get("spec"), dict)
    )


def _erro_do_metadata(metadata: dict) -> str | None:
    if a_mais := metadata.keys() - METADATA:
        return f"tire de metadata: {', '.join(sorted(a_mais))}. Ele só tem {', '.join(sorted(METADATA))}."
    if not isinstance(metadata.get("name"), str):
        return "falta o metadata.name, em texto (ponha aspas se for só número)."
    if metadata.get("namespace") != "pedidos":
        return "o metadata.namespace precisa ser pedidos."
    for campo, aceitas in CHAVES.items():
        mapa = metadata.get(campo, {})
        if not isinstance(mapa, dict) or not all(isinstance(v, str) for v in mapa.values()):
            return f"metadata.{campo} é uma lista de nome: 'texto'. Ponha aspas nos valores."
        for chave in mapa:
            if not any(chave == a or a.endswith("/") and chave.startswith(a) for a in aceitas):
                return f"tire {chave} de metadata.{campo}. Só se aceita {' e '.join(aceitas)}."
    return None


def _erro_do_pedido(docs: list, nome_do_arquivo: str) -> str | None:
    if len(docs) != 1:
        return f"tem {len(docs)} documentos YAML. Ponha um pedido por arquivo."
    [doc] = docs
    if not _tem_formato_de_pedido(doc):
        return f"não é um pedido. Ele tem metadata, spec e um destes kinds: {', '.join(TIPOS)}."
    if a_mais := doc.keys() - CAMPOS:
        return f"tire os campos {', '.join(sorted(a_mais))}. O pedido só tem {', '.join(sorted(CAMPOS))}."
    tipo = TIPOS[doc["kind"]]
    if doc.get("apiVersion") != tipo.api:
        return f"o apiVersion de {doc['kind']} é {tipo.api}. Corrija o campo."
    if erro := _erro_do_metadata(doc["metadata"]):
        return erro
    esperado = f"{tipo.prefixo}{nome_de(doc)}.yaml"
    if nome_do_arquivo != esperado:
        return (
            f"o pedido {doc['kind']} {nome_de(doc)} fica em "
            f"{PASTA}/{PASTA}/{esperado}. Renomeie o arquivo."
        )
    return None


def _submodulo(pasta: str) -> str:
    """O Git não guarda pasta vazia: vazia no checkout é submódulo."""
    return f"{pasta}: é um submódulo. Tire-o e ponha os arquivos dos pedidos."


def ler(raiz: pathlib.Path) -> tuple[list[tuple[str, dict]], list[str]]:
    """Devolve (arquivo, pedido) de cada pedido e o que está fora do lugar."""
    if raiz.is_symlink() or not raiz.is_dir():
        return [], [f"{raiz.name}: a pasta dos pedidos não existe ou é um link."]
    if not any(raiz.iterdir()):
        return [], [_submodulo(raiz.name)]
    docs, erros = [], []
    if (raiz.parent / ".gitmodules").exists():
        # O Argo CD baixa os submódulos; o checkout do check, não.
        erros.append(".gitmodules: submódulo não é aceito neste repositório. Apague o arquivo.")
    for caminho in sorted(raiz.rglob("*")):
        relativo = caminho.relative_to(raiz)
        pai = relativo.parent.as_posix()
        if pai not in (".", *PASTAS):
            continue  # A pasta de cima já é um erro.
        arquivo = f"{raiz.name}/{relativo.as_posix()}"
        if caminho.is_symlink():
            erros.append(f"{arquivo}: é um link. Ponha o arquivo do pedido no lugar dele.")
        elif caminho.is_dir():
            if relativo.as_posix() not in PASTAS:
                erros.append(
                    f"{arquivo}: pasta não aceita. Os pedidos ficam direto em {PASTA}/{PASTA}/."
                )
            elif not any(caminho.iterdir()):
                erros.append(_submodulo(arquivo))
        elif caminho.name == ".gitkeep":
            continue
        elif pai != PASTA or caminho.suffix != ".yaml":
            erros.append(
                f"{arquivo}: não é aceito aqui. Todo pedido é um arquivo .yaml em {PASTA}/{PASTA}/."
            )
        else:
            try:
                lidos = _ler_yaml(caminho.read_bytes())
            # ValueError: as recusas do _ler_yaml ou texto fora de UTF-8.
            except (yaml.YAMLError, ValueError) as erro:
                erros.append(f"{arquivo}: YAML inválido: {erro}")
                continue
            erro = _erro_do_pedido(lidos, caminho.name)
            if erro:
                erros.append(f"{arquivo}: {erro}")
            else:
                docs.append((arquivo, lidos[0]))
    return docs, erros


def ler_base(raiz: pathlib.Path) -> list[tuple[str, dict]]:
    """Os pedidos da main, mesmo os fora do padrão: o Argo CD já os aplicou.

    O que está errado lá só avisa, porque o PR pode ser a correção.
    """
    for erro in ler(raiz)[1]:
        print(f"::warning::na main, {_escapar(erro)}")
    docs = []
    for caminho in sorted(raiz.rglob("*")):
        if caminho.suffix not in (".yaml", ".yml", ".json") or not caminho.is_file():
            continue
        arquivo = f"{raiz.name}/{caminho.relative_to(raiz).as_posix()}"
        try:
            lidos = list(yaml.safe_load_all(caminho.read_bytes()))
        except (yaml.YAMLError, ValueError) as erro:
            print(f"::warning::na main, {_escapar(f'{arquivo}: não foi lido: {erro}')}")
            continue
        docs += [(arquivo, doc) for doc in lidos if _tem_formato_de_pedido(doc)]
    return docs


def _escapar(texto: str) -> str:
    """Quebra de linha vinda do PR viraria outro comando do GitHub Actions."""
    return texto.replace("%", "%25").replace("\r", "%0D").replace("\n", "%0A")


def encerrar(erros: list[str], sucesso: str) -> int:
    for erro in erros:
        print(f"::error::{_escapar(erro)}")
    if not erros:
        print(sucesso)
    return 1 if erros else 0

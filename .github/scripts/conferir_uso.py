"""Confere quem pede, a lista `usa` dos serviços e quem compartilha buckets.

1. Todo recurso que um serviço usa precisa ter o pedido dele na pasta. Assim,
   o PR que apaga um banco ou um bucket ainda em uso falha, e o que liga um
   recurso que não existe também.
2. O recurso é do time do serviço; de outro time, só o bucket que o dono
   compartilha com o time do serviço (`compartilhadoCom`). O banco nunca:
   ele mora no namespace do serviço. Por isso, o pedido de banco também só
   vale no namespace `app-<serviço>` de um serviço da pasta, do mesmo time. O
   nome do serviço não tem `-pr-`: `app-loja-pr-7` é o preview do PR 7 da loja.
3. Mudou o `compartilhadoCom` de um bucket (ou nasceu um bucket com ele): o
   autor do PR, ou quem o aprovou, precisa ser do time dono no catálogo.
4. O PR não apaga um serviço que tem banco: o banco mora no namespace do
   serviço, que sai junto. Vale mesmo se o PR apaga também o pedido do
   banco: ele sai antes, num PR só dele.
5. Criar, mudar ou apagar um pedido é do time dono ou da plataforma: o autor do
   PR, ou quem o aprovou, precisa ser de um dos dois. Se o time do pedido muda,
   vale para o de antes e para o de depois.
6. A anotação trilha.io/solicitante, quando nasce ou muda, é o autor do PR ou
   quem o aprovou: a Promise a copia para o catálogo.

Antes delas, o pedidos.py recusa o que está fora do lugar ou do formato.

O portal confere o mesmo antes de abrir o PR; este check vale para o PR
feito à mão. A Promise `servico` recusa de novo no cluster.

Uso:
  python conferir_uso.py <pasta pedidos/> [--base <pasta na base>]
      [--entidades <entities.yaml>] [--autor <login>] [--aprovadores a,b]
"""

import argparse
import pathlib
import sys

import yaml

from pedidos import encerrar, ler, ler_base, nome_de, time_de

# Mexe no pedido de qualquer time, como no portal (accessPolicy.ts).
PLATAFORMA = "plataforma"
SOLICITANTE = "trilha.io/solicitante"

# O `kind` do pedido de cada tipo da lista `usa`.
KIND = {"bucket": "Bucket", "banco": "postgresql"}

# O namespace de um preview é app-<serviço>-pr-<número do PR>.
PREVIEW = "-pr-"


def compartilhado(doc: dict) -> list[str]:
    return sorted(str(t) for t in (doc.get("spec") or {}).get("compartilhadoCom") or [])


def conferir_lugar_do_banco(docs: list) -> list[str]:
    """Regra 2: o banco fica no namespace de um serviço do time dele."""
    erros = []
    dono_do_namespace = {}
    for arquivo, doc in docs:
        if doc.get("kind") != "Servico":
            continue
        servico = nome_de(doc)
        if PREVIEW in servico:
            erros.append(
                f"{arquivo}: o nome do serviço {servico} tem {PREVIEW}, que é dos ambientes "
                "de preview. Escolha outro nome."
            )
            continue
        dono_do_namespace[f"app-{servico}"] = time_de(doc)
    for arquivo, doc in docs:
        if doc.get("kind") != "postgresql":
            continue
        banco, time = nome_de(doc), time_de(doc)
        namespace = str((doc.get("spec") or {}).get("namespace") or "")
        dono = dono_do_namespace.get(namespace)
        if dono is None:
            erros.append(
                f"{arquivo}: o banco {banco} fica no namespace {namespace or '(vazio)'}, que não é "
                "de um serviço com pedido nesta pasta. Use app-<serviço>, com o serviço "
                "pedido antes ou neste PR. Se este PR apaga o serviço, apague antes o "
                "banco, num PR só dele."
            )
        elif dono != time:
            erros.append(
                f"{arquivo}: o banco {banco}, do time {time}, fica no namespace {namespace}, de um "
                f"serviço do time {dono}. O banco é sempre do time do serviço."
            )
    return erros


def conferir_uso(docs: list) -> list[str]:
    """Regras 1 e 2, só com os pedidos do PR."""
    erros = conferir_lugar_do_banco(docs)
    pedidos = {(doc.get("kind"), nome_de(doc)): doc for _, doc in docs}
    for arquivo, doc in docs:
        if doc.get("kind") != "Servico":
            continue
        servico, time = nome_de(doc), time_de(doc)
        for item in (doc.get("spec") or {}).get("usa") or []:
            tipo = (item or {}).get("tipo")
            recurso = (item or {}).get("nome")
            kind = KIND.get(tipo)
            if kind is None:
                erros.append(f"{arquivo}: {servico} usa o tipo {tipo}, sem suporte")
                continue
            pedido = pedidos.get((kind, recurso))
            if pedido is None:
                erros.append(
                    f"{arquivo}: {servico} usa o {tipo} {recurso}, que não tem "
                    "pedido nesta pasta. Se este PR apaga o recurso, tire-o "
                    "antes do serviço, na aba Recursos do portal."
                )
                continue
            dono = time_de(pedido)
            if dono == time:
                continue
            if tipo == "bucket" and time in compartilhado(pedido):
                continue
            erros.append(
                f"{arquivo}: {servico}, do time {time}, usa o {tipo} {recurso}, "
                f"do time {dono}, que não o compartilha com o time {time}."
                + (
                    " O dono inclui o time em compartilhadoCom."
                    if tipo == "bucket"
                    else " Banco é sempre do time do serviço."
                )
            )
    return erros


def membros(entidades: pathlib.Path) -> dict[str, set[str]]:
    """Time -> logins (nomes de User) do catálogo."""
    por_time: dict[str, set[str]] = {}
    curto = lambda ref: str(ref).split("/")[-1].split(":")[-1]
    for doc in yaml.safe_load_all(entidades.read_text(encoding="utf-8")):
        if not isinstance(doc, dict):
            continue
        spec = doc.get("spec") or {}
        if doc.get("kind") == "User":
            for time in spec.get("memberOf") or []:
                por_time.setdefault(curto(time), set()).add(nome_de(doc).lower())
        if doc.get("kind") == "Group":
            for pessoa in spec.get("members") or []:
                por_time.setdefault(nome_de(doc), set()).add(curto(pessoa).lower())
    return por_time


def conferir_compartilhamento(
    docs: list,
    base: list,
    por_time: dict[str, set[str]] | None,
    pessoas: list[str],
) -> list[str]:
    """Regra 3: quem muda `compartilhadoCom` é do time dono do bucket."""
    antes = {nome_de(d): compartilhado(d) for _, d in base if d.get("kind") == "Bucket"}
    erros = []
    for arquivo, doc in docs:
        if doc.get("kind") != "Bucket":
            continue
        nome, agora = nome_de(doc), compartilhado(doc)
        if agora == antes.get(nome, []):
            continue
        dono = time_de(doc)
        if por_time is None:
            erros.append(
                f"{arquivo}: o compartilhamento de {nome} mudou, e o check não "
                "leu os times do catálogo para saber quem é do time dono."
            )
            continue
        do_time = por_time.get(dono, set())
        if not any(p.lower() in do_time for p in pessoas if p):
            erros.append(
                f"{arquivo}: só o time {dono} muda com quem {nome} é "
                f"compartilhado. Peça a aprovação de alguém do time {dono}."
            )
    return erros


def conferir_servico_apagado(docs: list, base: list) -> list[str]:
    """Regra 4: serviço apagado (ou renomeado) não pode ter banco."""
    servicos = {nome_de(d) for _, d in docs if d.get("kind") == "Servico"}
    # Os bancos da base também contam: apagar os dois no mesmo PR perde os dados.
    bancos: dict[str, set[str]] = {}
    for _, doc in [*base, *docs]:
        if doc.get("kind") == "postgresql":
            namespace = str((doc.get("spec") or {}).get("namespace", ""))
            bancos.setdefault(namespace, set()).add(nome_de(doc))
    erros = []
    for arquivo, doc in base:
        if doc.get("kind") != "Servico" or nome_de(doc) in servicos:
            continue
        nome = nome_de(doc)
        for banco in sorted(bancos.get(f"app-{nome}", ())):
            erros.append(
                f"{arquivo}: este PR apaga o serviço {nome}, e o banco {banco} "
                f"mora no namespace app-{nome}, que sai junto com os dados. "
                "Apague antes o banco, num PR só dele."
            )
    return erros


def mudancas(raiz: pathlib.Path, docs: list, raiz_base: pathlib.Path, base: list) -> list:
    """(arquivo, antes, depois) de cada pedido criado (sem antes), mudado ou apagado (sem depois).

    Compara o arquivo, e não os campos: até um comentário conta como mudança, e
    nada depende de como o PyYAML lê cada valor.
    """
    chave = lambda doc: (doc["kind"], nome_de(doc))
    novos = {chave(doc): (arquivo, doc) for arquivo, doc in docs}
    velhos = {chave(doc): (arquivo, doc) for arquivo, doc in base}
    lista = []
    for pedido in sorted(novos.keys() | velhos.keys()):
        arquivo, depois = novos.get(pedido, (None, None))
        arquivo_antes, antes = velhos.get(pedido, (None, None))
        if arquivo == arquivo_antes and (
            (raiz.parent / arquivo).read_bytes() == (raiz_base.parent / arquivo).read_bytes()
        ):
            continue
        lista.append((arquivo or arquivo_antes, antes, depois))
    return lista


def conferir_quem_pede(mudados: list, por_time: dict[str, set[str]] | None, pessoas: list[str]) -> list[str]:
    """Regras 5 e 6."""
    if mudados and por_time is None:
        return ["O check não leu os times do catálogo para saber quem pode mudar os pedidos."]
    logins = {p.lower() for p in pessoas if p}
    solicitante_de = lambda doc: ((doc or {"metadata": {}})["metadata"].get("annotations") or {}).get(SOLICITANTE)
    erros = []
    for arquivo, antes, depois in mudados:
        for time in sorted({time_de(doc) for doc in (antes, depois) if doc}):
            if not logins & (por_time.get(time, set()) | por_time.get(PLATAFORMA, set())):
                erros.append(
                    f"{arquivo}: este pedido é do time {time}. Peça a aprovação de alguém do time "
                    f"{time} ou da {PLATAFORMA}, dada depois do último commit."
                )
        solicitante = solicitante_de(depois)
        if solicitante and solicitante != solicitante_de(antes):
            if solicitante.lower() not in {f"user:default/{login}" for login in logins}:
                erros.append(
                    f"{arquivo}: {SOLICITANTE} é {solicitante}, que não é o autor do último commit "
                    "deste PR nem quem o aprovou. Use user:default/<login> de um deles."
                )
    return erros


def main(argumentos: list[str] | None = None) -> int:
    args = argparse.ArgumentParser()
    args.add_argument("pasta", nargs="?", default="pedidos")
    args.add_argument("--base")
    args.add_argument("--entidades")
    args.add_argument("--autor", default="")
    args.add_argument("--aprovadores", default="")
    o = args.parse_args(argumentos)

    docs, fora_do_lugar = ler(pathlib.Path(o.pasta))
    if fora_do_lugar:
        # Sem todos os pedidos lidos, as regras abaixo dariam erros falsos.
        return encerrar(fora_do_lugar, "")
    erros = conferir_uso(docs)
    if o.base is not None:
        base = ler_base(pathlib.Path(o.base))
        por_time = membros(pathlib.Path(o.entidades)) if o.entidades else None
        pessoas = [o.autor, *o.aprovadores.split(",")]
        erros += conferir_compartilhamento(docs, base, por_time, pessoas)
        erros += conferir_servico_apagado(docs, base)
        mudados = mudancas(pathlib.Path(o.pasta), docs, pathlib.Path(o.base), base)
        erros += conferir_quem_pede(mudados, por_time, pessoas)
    return encerrar(erros, "Quem pede, recursos em uso e serviços apagados conferidos, sem erro.")


if __name__ == "__main__":
    sys.exit(main())

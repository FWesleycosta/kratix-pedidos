"""Confere a lista `usa` dos pedidos `Servico` e quem compartilha buckets.

1. Todo recurso que um serviço usa precisa ter o pedido dele na pasta. Assim,
   o PR que apaga um banco ou um bucket ainda em uso falha, e o que liga um
   recurso que não existe também.
2. O recurso é do time do serviço; de outro time, só o bucket que o dono
   compartilha com o time do serviço (`compartilhadoCom`). O banco nunca:
   ele mora no namespace do serviço.
3. Mudou o `compartilhadoCom` de um bucket (ou nasceu um bucket com ele): o
   autor do PR, ou quem o aprovou, precisa ser do time dono no catálogo.
4. O PR não apaga um serviço que tem banco: o banco mora no namespace do
   serviço, que sai junto. Vale mesmo se o PR apaga também o pedido do
   banco: ele sai antes, num PR só dele.

O portal confere o mesmo antes de abrir o PR; este check vale para o PR
feito à mão. A Promise `servico` recusa de novo no cluster.

Uso:
  python conferir_uso.py <pasta> [--base <pasta na base>]
      [--entidades <entities.yaml>] [--autor <login>] [--aprovadores a,b]
"""

import argparse
import pathlib
import sys

import yaml

# O `kind` do pedido de cada tipo da lista `usa`.
KIND = {"bucket": "Bucket", "banco": "postgresql"}


def ler(pasta: pathlib.Path):
    """Devolve (arquivo, documento) de cada YAML da pasta; None se inválido."""
    if not pasta.is_dir():
        return
    for arquivo in sorted(pasta.glob("*.y*ml")):
        try:
            for doc in yaml.safe_load_all(arquivo.read_text(encoding="utf-8")):
                if isinstance(doc, dict):
                    yield arquivo.name, doc
        except yaml.YAMLError:
            yield arquivo.name, None


def nome_de(doc: dict) -> str:
    return str((doc.get("metadata") or {}).get("name", ""))


def time_de(doc: dict) -> str:
    """O time dono: `spec.time` no bucket e no serviço, `teamId` no banco."""
    spec = doc.get("spec") or {}
    return str(spec.get("time") or spec.get("teamId") or "")


def compartilhado(doc: dict) -> list[str]:
    return sorted(str(t) for t in (doc.get("spec") or {}).get("compartilhadoCom") or [])


def conferir_uso(docs: list) -> list[str]:
    """Regras 1 e 2, só com os pedidos do PR."""
    erros = [f"{nome}: YAML inválido" for nome, doc in docs if doc is None]
    pedidos = {(doc.get("kind"), nome_de(doc)): doc for _, doc in docs if doc}
    for arquivo, doc in docs:
        if not doc or doc.get("kind") != "Servico":
            continue
        servico, time = nome_de(doc) or arquivo, time_de(doc)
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
    antes = {nome_de(d): compartilhado(d) for _, d in base if d and d.get("kind") == "Bucket"}
    erros = []
    for arquivo, doc in docs:
        if not doc or doc.get("kind") != "Bucket":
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
    servicos = {nome_de(d) for _, d in docs if d and d.get("kind") == "Servico"}
    # Os bancos da base também contam: apagar os dois no mesmo PR perde os dados.
    bancos: dict[str, set[str]] = {}
    for _, doc in [*base, *docs]:
        if doc and doc.get("kind") == "postgresql":
            namespace = str((doc.get("spec") or {}).get("namespace", ""))
            bancos.setdefault(namespace, set()).add(nome_de(doc))
    erros = []
    for arquivo, doc in base:
        if not doc or doc.get("kind") != "Servico" or nome_de(doc) in servicos:
            continue
        nome = nome_de(doc)
        for banco in sorted(bancos.get(f"app-{nome}", ())):
            erros.append(
                f"{arquivo}: este PR apaga o serviço {nome}, e o banco {banco} "
                f"mora no namespace app-{nome}, que sai junto com os dados. "
                "Apague antes o banco, num PR só dele."
            )
    return erros


def main() -> int:
    args = argparse.ArgumentParser()
    args.add_argument("pasta", nargs="?", default="pedidos/pedidos")
    args.add_argument("--base")
    args.add_argument("--entidades")
    args.add_argument("--autor", default="")
    args.add_argument("--aprovadores", default="")
    o = args.parse_args()

    docs = list(ler(pathlib.Path(o.pasta)))
    erros = conferir_uso(docs)
    if o.base is not None:
        base = list(ler(pathlib.Path(o.base)))
        por_time = membros(pathlib.Path(o.entidades)) if o.entidades else None
        pessoas = [o.autor, *o.aprovadores.split(",")]
        erros += conferir_compartilhamento(docs, base, por_time, pessoas)
        erros += conferir_servico_apagado(docs, base)
    for erro in erros:
        print(f"::error::{erro}")
    if not erros:
        print("Recursos em uso e serviços apagados conferidos, sem erro.")
    return 1 if erros else 0


if __name__ == "__main__":
    sys.exit(main())

"""Confere os pedidos contra os times e os sistemas do catálogo do portal.

1. O time do pedido existe: é um Group com type: team.
2. O sistema, quando o pedido diz qual é, existe.
3. O rótulo trilha.io/time é o mesmo time do spec.
4. Há o que conferir: nenhum pedido só passa se o PR apagou os últimos.

Antes delas, o pedidos.py recusa o que está fora do lugar ou do formato.

Uso:
  python conferir_catalogo.py <pasta pedidos/> --entidades <entities.yaml>
      [--base <pasta na base>]
"""

import argparse
import pathlib
import sys

import yaml

from pedidos import encerrar, ler, ler_base, time_de


def times_e_sistemas(entidades: pathlib.Path) -> tuple[set[str], set[str]]:
    times, sistemas = set(), set()
    for doc in yaml.safe_load_all(entidades.read_text(encoding="utf-8")):
        if not isinstance(doc, dict):
            continue
        nome = (doc.get("metadata") or {}).get("name")
        if doc.get("kind") == "Group" and (doc.get("spec") or {}).get("type") == "team":
            times.add(nome)
        elif doc.get("kind") == "System":
            sistemas.add(nome)
    return times, sistemas


def sistema_de(doc: dict) -> str:
    """O contrato do banco não tem o campo: o sistema vai numa anotação."""
    if doc["kind"] == "postgresql":
        return str((doc["metadata"].get("annotations") or {}).get("trilha.io/sistema") or "")
    return str(doc["spec"].get("sistema") or "")


def conferir_catalogo(docs: list, times: set[str], sistemas: set[str]) -> list[str]:
    erros = []
    for arquivo, doc in docs:
        time, sistema = time_de(doc), sistema_de(doc)
        if time not in times:
            erros.append(
                f"{arquivo}: o time '{time}' não existe no catálogo. "
                f"Use um destes: {', '.join(sorted(times))}."
            )
        if sistema and sistema not in sistemas:
            erros.append(
                f"{arquivo}: o sistema '{sistema}' não existe no catálogo. "
                f"Use um destes: {', '.join(sorted(sistemas))}."
            )
        rotulo = (doc["metadata"].get("labels") or {}).get("trilha.io/time")
        if rotulo != time:
            erros.append(
                f"{arquivo}: o rótulo trilha.io/time é '{rotulo or ''}', e o time "
                f"do pedido é '{time}'. Deixe os dois iguais."
            )
    return erros


def main(argumentos: list[str] | None = None) -> int:
    args = argparse.ArgumentParser()
    args.add_argument("pasta", nargs="?", default="pedidos")
    args.add_argument("--entidades", required=True)
    args.add_argument("--base")
    o = args.parse_args(argumentos)

    docs, erros = ler(pathlib.Path(o.pasta))
    if not erros and not docs and not (o.base and ler_base(pathlib.Path(o.base))):
        erros = [f"{o.pasta}: nenhum pedido para conferir. Confira se a pasta mudou de lugar."]
    erros += conferir_catalogo(docs, *times_e_sistemas(pathlib.Path(o.entidades)))
    return encerrar(erros, f"{len(docs)} pedidos conferidos com o catálogo, sem erro.")


if __name__ == "__main__":
    sys.exit(main())

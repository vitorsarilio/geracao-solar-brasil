"""Confere se os arquivos da ANEEL são da mesma publicação antes de rodar o dbt.

A relação principal e o arquivo técnico fotovoltaico são publicados separadamente. Quando
um deles é atualizado e o outro não, os dois deixam de bater (potências revisadas,
códigos que sumiram, sistemas novos sem data de conexão) e os testes do dbt barram a
publicação. Nesse caso o pipeline só avisa e espera: o site fica com os últimos marts
consistentes e a próxima execução tenta de novo.

Uso: python -m ingestao.sincronia [--dir-raw data/raw]
Escreve `sincronizado=true|false` em $GITHUB_OUTPUT (quando existir) e termina com 0.
"""

import argparse
import os
import sys
from pathlib import Path

import duckdb

from ingestao.config import DIR_RAW, RECURSOS_ANEEL


def data_de_publicacao(parquet: Path) -> str:
    """Data (AAAA-MM-DD) em que a ANEEL gerou o arquivo, a mais recente que ele traz."""
    if not parquet.exists():
        raise FileNotFoundError(f"{parquet} não existe: rode a ingestão antes.")
    (data,) = duckdb.execute(
        "select max(DatGeracaoConjuntoDados) from read_parquet(?)", [str(parquet)]
    ).fetchone()
    if not data:
        raise RuntimeError(f"{parquet.name} não tem a coluna DatGeracaoConjuntoDados preenchida.")
    return str(data)


def verificar(dir_raw: Path) -> tuple[bool, str]:
    """Devolve (sincronizado, mensagem) para os arquivos da ANEEL em dir_raw."""
    datas = {cfg.tabela: data_de_publicacao(dir_raw / f"{cfg.tabela}.parquet") for cfg in RECURSOS_ANEEL}
    if len(set(datas.values())) == 1:
        (data,) = set(datas.values())
        return True, f"Os arquivos da ANEEL são da mesma publicação ({data})."
    detalhe = ", ".join(f"{tabela}: {data}" for tabela, data in sorted(datas.items()))
    return False, (
        "Os arquivos da ANEEL são de publicações diferentes "
        f"({detalhe}). O dbt não vai rodar nesta execução: o site segue com os últimos "
        "dados consistentes até a ANEEL atualizar o arquivo que ficou para trás."
    )


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--dir-raw", type=Path, default=DIR_RAW)
    args = parser.parse_args(argv)

    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sincronizado, mensagem = verificar(args.dir_raw)

    if sincronizado:
        print(mensagem)
    else:
        print(f"::warning title=Aguardando a ANEEL::{mensagem}")

    saida = os.environ.get("GITHUB_OUTPUT")
    if saida:
        with open(saida, "a", encoding="utf-8") as f:
            f.write(f"sincronizado={'true' if sincronizado else 'false'}\n")
    resumo = os.environ.get("GITHUB_STEP_SUMMARY")
    if resumo and not sincronizado:
        with open(resumo, "a", encoding="utf-8") as f:
            f.write(f"### Aguardando a ANEEL\n\n{mensagem}\n")


if __name__ == "__main__":
    main()

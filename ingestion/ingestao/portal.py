"""Confere se o portal da ANEEL responde antes de gastar minutos na ingestão.

Desde 13/11/2026 os runners do GitHub não conseguem abrir conexão com o portal de dados
abertos da ANEEL (timeout de TCP, mesmo com o portal no ar para o resto do mundo). Sem esta
checagem, cada execução gastava mais de 10 minutos em retentativas antes de falhar.

Com o portal fora do ar, o pipeline pula a ingestão, o dbt e o site e avisa: o site segue
com os últimos marts publicados. Para o problema não ficar escondido, se esses dados já
tiverem mais de LIMITE_DIAS dias (o mesmo limite de erro do `dbt source freshness`),
a checagem termina com erro e a execução fica vermelha.

Uso: python -m ingestao.portal [--dir-marts data/marts]
Escreve `acessivel=true|false` em $GITHUB_OUTPUT (quando existir).
"""

import argparse
import os
import sys
import time
from collections.abc import Callable
from datetime import date
from pathlib import Path

import duckdb
import requests

from ingestao.config import CKAN_PACKAGE_SHOW, PACOTE_GD, RAIZ_PROJETO, USER_AGENT

TENTATIVAS = 3
TIMEOUT_S = 10
PAUSA_S = 10
LIMITE_DIAS = 75  # igual ao error_after de transform/models/staging/aneel/_aneel__sources.yml


def portal_acessivel(
    get: Callable = requests.get,
    dormir: Callable[[float], None] = time.sleep,
    tentativas: int = TENTATIVAS,
) -> tuple[bool, str]:
    """Devolve (acessível, último erro). Qualquer falha de conexão ou resposta de erro conta."""
    erro = ""
    for n in range(1, tentativas + 1):
        try:
            resposta = get(
                CKAN_PACKAGE_SHOW,
                params={"id": PACOTE_GD},
                timeout=TIMEOUT_S,
                headers={"User-Agent": USER_AGENT},
            )
            resposta.raise_for_status()
            return True, ""
        except requests.RequestException as e:
            erro = type(e).__name__
        if n < tentativas:
            dormir(PAUSA_S)
    return False, erro


def ultima_publicacao(dir_marts: Path) -> date | None:
    """Data de publicação da ANEEL dos marts versionados; None se ainda não existem."""
    parquet = dir_marts / "mart_gd_solar_resumo.parquet"
    if not parquet.exists():
        return None
    (data,) = duckdb.execute(
        "select max(data_publicacao_dados) from read_parquet(?)", [str(parquet)]
    ).fetchone()
    return data


def avaliar(erro: str, publicada: date | None, hoje: date) -> tuple[str, str]:
    """Devolve (nivel, mensagem) para um portal inacessível: 'warning' ou 'error'."""
    base = f"O portal de dados abertos da ANEEL não respondeu a partir do GitHub ({TENTATIVAS} tentativas; último erro: {erro})."
    if publicada is None:
        return "warning", f"{base} Não há marts versionados para comparar."
    dias = (hoje - publicada).days
    desde = publicada.strftime("%d/%m/%Y")
    if dias > LIMITE_DIAS:
        return "error", (
            f"{base} O site está com os dados de {desde}, de {dias} dias atrás "
            f"(limite: {LIMITE_DIAS}). Precisa de atenção: rode o pipeline em outro lugar "
            "ou peça à ANEEL para liberar o acesso."
        )
    return "warning", f"{base} Esta execução não baixa nada; o site segue com os dados de {desde} ({dias} dias)."


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--dir-marts", type=Path, default=RAIZ_PROJETO / "data" / "marts")
    args = parser.parse_args(argv)

    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    acessivel, erro = portal_acessivel()

    saida = os.environ.get("GITHUB_OUTPUT")
    if saida:
        with open(saida, "a", encoding="utf-8") as f:
            f.write(f"acessivel={'true' if acessivel else 'false'}\n")

    if acessivel:
        print("Portal da ANEEL acessível.")
        return

    nivel, mensagem = avaliar(erro, ultima_publicacao(args.dir_marts), date.today())
    print(f"::{nivel} title=Portal da ANEEL inacessível::{mensagem}")
    resumo = os.environ.get("GITHUB_STEP_SUMMARY")
    if resumo:
        with open(resumo, "a", encoding="utf-8") as f:
            f.write(f"### Portal da ANEEL inacessível\n\n{mensagem}\n")
    if nivel == "error":
        sys.exit(1)


if __name__ == "__main__":
    main()

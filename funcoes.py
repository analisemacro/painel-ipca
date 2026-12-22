"""Funções para trabalhar com séries do SGS/Banco Central.

Este arquivo só define as funções; sozinho, ele não baixa nem mostra nada.
Para usá-las em outro script: from funcoes import baixar_sgs, acumular_12m
"""

import json
import urllib.request

import pandas as pd


# --- 1. Baixar uma série --------------------------------------------
# data_inicio="01/01/2010" é um valor padrão: vale quando a data não é informada.
#   baixar_sgs(433)                -> desde 01/01/2010
#   baixar_sgs(433, "01/01/2020")  -> desde 01/01/2020
def baixar_sgs(codigo, data_inicio="01/01/2010"):
    """Baixa uma série do SGS e devolve uma tabela com as colunas data e valor.

    codigo: número da série no SGS (433 é o IPCA, por exemplo).
    data_inicio: primeira data desejada, em texto, no formato dia/mês/ano.
    """
    url = (
        f"https://api.bcb.gov.br/dados/serie/bcdata.sgs.{codigo}/dados"
        f"?formato=json&dataInicial={data_inicio}"
    )

    with urllib.request.urlopen(url, timeout=120) as resposta:
        registros = json.loads(resposta.read().decode("utf-8"))

    # Data e valor chegam como texto: convertemos para data e para número
    return (
        pd.DataFrame(registros)
        .assign(
            data=lambda t: pd.to_datetime(t["data"], format="%d/%m/%Y"),
            valor=lambda t: pd.to_numeric(t["valor"]),
        )
        [["data", "valor"]]
        .sort_values("data", ignore_index=True)
    )


# --- 2. Acumular em 12 meses ----------------------------------------
# Não basta somar as 12 variações: cada alta incide sobre preços que já
# subiram antes (juros sobre juros). Por isso multiplicamos os fatores.
def acumular_12m(variacoes):
    """Recebe as variações mensais (em %) e devolve o acumulado em 12 meses (em %).

    variacoes: coluna de uma tabela, com um valor por mês, em ordem de data
    e sem meses faltando. Os 11 primeiros resultados ficam vazios (NaN),
    porque ainda não há 12 meses para acumular.
    """
    # 0,75% vira o fator 1.0075
    fatores = 1 + variacoes / 100

    # rolling(12) é uma janela que anda mês a mês, sempre com os 12 últimos;
    # prod() multiplica os 12 fatores que estão dentro dela
    produto = fatores.rolling(12).apply(lambda janela: janela.prod())

    # O caminho de volta: o fator 1.0418 vira 4,18%
    return (produto - 1) * 100

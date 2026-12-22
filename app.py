"""Painel do IPCA acumulado em 12 meses, com um assistente de IA.

O modelo e a chave do assistente ficam no arquivo .env, fora do código.

Para abrir, rode nesta pasta: uv run shiny run app.py --reload --launch-browser
"""

import asyncio
import os
from pathlib import Path

from chatlas import ChatAuto
from dotenv import load_dotenv
from plotnine import (
    aes,
    geom_hline,
    geom_line,
    geom_point,
    geom_text,
    ggplot,
    labs,
    scale_x_datetime,
    scale_y_continuous,
    theme_minimal,
)
from shiny import App, render, ui
from shinychat import Chat, chat_ui

from funcoes import acumular_12m, baixar_sgs


# --- 1. Baixar os dados ---------------------------------------------
# Este trecho roda uma única vez, quando o app é iniciado. Para buscar um
# mês recém-divulgado, basta parar o app e iniciar de novo.
serie_completa = (
    baixar_sgs(433)
    .assign(acumulado_12m=lambda t: acumular_12m(t["valor"]))
)

# O gráfico e a tabela usam só os meses com acumulado. Os 11 primeiros ficam
# vazios, porque ainda não há 12 meses para acumular.
ipca = serie_completa.dropna(subset=["acumulado_12m"])

# A série começa em janeiro de 2010, então o primeiro acumulado é o de
# dezembro de 2010. O seletor começa em 2011, o primeiro ano completo.
anos = list(range(2011, ipca["data"].max().year + 1))


# --- 2. Escrever números no formato brasileiro ----------------------
def formatar_pct(valor):
    """4.183 vira "4,18%"."""
    return f"{valor:.2f}%".replace(".", ",")


# --- 3. Preparar o assistente de IA ---------------------------------
# load_dotenv() lê o .env e deixa cada linha disponível em os.environ. A chave
# não aparece aqui: o chatlas a busca sozinho, pelo nome GEMINI_API_KEY.
load_dotenv(Path(__file__).parent / ".env")

# Provedor e modelo, no formato "provedor/modelo". Para trocar, mude o .env.
modelo = os.environ["CHAT_MODELO"]

# O modelo não enxerga o painel: ele só conhece o que enviamos em texto.
# Por isso a série vira uma lista com uma linha por mês, como
# "11/2026; 0,36%; 4,82%".
linhas = (
    serie_completa
    .assign(
        mes=lambda t: t["data"].dt.strftime("%m/%Y"),
        no_mes=lambda t: t["valor"].map(formatar_pct),
        # na_action="ignore" pula os meses vazios, que viram "sem dado"
        em_12_meses=lambda t: (
            t["acumulado_12m"].map(formatar_pct, na_action="ignore").fillna("sem dado")
        ),
    )
    .apply(lambda t: f"{t['mes']}; {t['no_mes']}; {t['em_12_meses']}", axis=1)
)
primeiro_mes = f"{serie_completa['data'].min():%m/%Y}"
ultimo_mes = f"{serie_completa['data'].max():%m/%Y}"

# O modelo às vezes erra ao procurar o maior valor numa lista longa. O pandas
# não erra: calculamos os extremos aqui e entregamos a resposta pronta.
def descrever_extremos(coluna):
    """Devolve o maior e o menor valor de uma coluna, com os seus meses."""
    # idxmax() e idxmin() dão a linha onde está o maior e o menor valor
    maior = serie_completa.loc[serie_completa[coluna].idxmax()]
    menor = serie_completa.loc[serie_completa[coluna].idxmin()]
    return (
        f"maior {formatar_pct(maior[coluna])} em {maior['data']:%m/%Y}, "
        f"menor {formatar_pct(menor[coluna])} em {menor['data']:%m/%Y}"
    )


# As instruções vão junto com todas as perguntas e definem como ele responde
instrucoes = f"""
Você é o assistente de um painel sobre o IPCA, a inflação oficial do Brasil.

Regras:
- Responda sempre em português do Brasil, de forma curta e clara.
- Use somente os números da série abaixo. Não use números de memória.
- Se o dado pedido não estiver na série (outro período, outro índice, grupos
  do IPCA, previsões), diga que não tem esse dado e informe o que a série cobre.
- Diga sempre a que mês o número se refere e se ele é a variação no mês ou o
  acumulado em 12 meses.
- A inflação de um ano fechado é o acumulado em 12 meses de dezembro. Não some
  as variações mensais.
- Escreva os números com vírgula decimal, como 0,36%.

A série vai de {primeiro_mes} a {ultimo_mes}. O último mês disponível é {ultimo_mes}.
Fonte: IBGE, via SGS/Banco Central (série 433). Acumulado: cálculo próprio.

Extremos de toda a série:
- Variação no mês: {descrever_extremos("valor")}.
- Acumulado em 12 meses: {descrever_extremos("acumulado_12m")}.

Mês; variação no mês; acumulado em 12 meses
{chr(10).join(linhas)}
"""


# --- 4. Montar a página ---------------------------------------------
# A página (ui) diz o que aparece e onde. Cada output_...("nome") reserva um
# espaço, que a função de mesmo nome preenche no servidor (parte 5).
pagina = ui.page_sidebar(
    ui.sidebar(
        # A janela de conversa. As respostas chegam pelo servidor (parte 5)
        chat_ui(
            "conversa",
            greeting="Olá! Pergunte sobre o IPCA do mês ou o acumulado em 12 meses.",
            placeholder="Escreva sua pergunta...",
            # A conversa não é guardada: recarregar a página começa outra
            history=False,
            allow_attachments=False,
        ),
        title="Assistente de IA",
        position="right",
        width=380,
    ),
    ui.input_select(
        "ano_inicial",
        "Ano inicial do gráfico",
        choices=[str(ano) for ano in anos],
        selected="2016",
    ),
    ui.card(
        ui.card_header("IPCA acumulado em 12 meses"),
        ui.output_plot("grafico"),
        full_screen=True,
        min_height="400px",
    ),
    ui.card(
        ui.card_header("Últimos seis meses"),
        ui.output_data_frame("tabela"),
        # A tabela fica do tamanho das suas linhas; o gráfico usa o que sobra
        fill=False,
    ),
    title="Painel do IPCA",
    lang="pt-BR",
    fillable=True,
)


# --- 5. Preencher o gráfico, a tabela e o chat ----------------------
def servidor(input, output, session):

    # O gráfico lê input.ano_inicial(). Por isso o Shiny o refaz sozinho
    # sempre que alguém escolhe outro ano.
    @render.plot(alt="Linha do IPCA acumulado em 12 meses a partir do ano escolhido")
    def grafico():
        # O seletor devolve texto ("2016"); convertemos para número
        ano = int(input.ano_inicial())
        dados = ipca.query("data.dt.year >= @ano")

        # O mês mais recente ganha um ponto e um rótulo
        ultimo = dados.tail(1).assign(
            rotulo=lambda t: t["acumulado_12m"].map(formatar_pct)
        )

        # Períodos curtos pedem marcas mais próximas no eixo das datas
        quantos_anos = anos[-1] - ano + 1
        if quantos_anos <= 2:
            espaco, formato = "3 months", "%m/%Y"
        elif quantos_anos <= 8:
            espaco, formato = "1 year", "%Y"
        else:
            espaco, formato = "2 years", "%Y"

        return (
            ggplot(dados, aes(x="data", y="acumulado_12m"))
            + geom_hline(yintercept=0, color="#7f7f7f", size=0.5)
            + geom_line(color="#1f4e79", size=1)
            + geom_point(data=ultimo, color="#1f4e79", size=2.5)
            # nudge_y: sobe o rótulo um pouco, para não cobrir o ponto
            + geom_text(aes(label="rotulo"), data=ultimo, nudge_y=0.8, size=10)
            # expand: espaço extra à direita, para o rótulo não ser cortado
            + scale_x_datetime(
                date_breaks=espaco, date_labels=formato, expand=(0.03, 0, 0.07, 0)
            )
            # A escala vertical é fixa, para comparar um ano inicial com outro
            + scale_y_continuous(breaks=[0, 2, 4, 6, 8, 10, 12], limits=(0, 13))
            + labs(
                x="",
                y="% em 12 meses",
                caption="Fonte: IBGE, via SGS/Banco Central (série 433). Acumulado: cálculo próprio.",
            )
            + theme_minimal()
        )

    # A tabela não usa o seletor: mostra sempre os seis meses mais recentes
    @render.data_frame
    def tabela():
        ultimos = (
            ipca
            .tail(6)
            # Do mês mais recente para o mais antigo
            .sort_values("data", ascending=False)
            .assign(
                mes=lambda t: t["data"].dt.strftime("%m/%Y"),
                no_mes=lambda t: t["valor"].map(formatar_pct),
                em_12_meses=lambda t: t["acumulado_12m"].map(formatar_pct),
            )
            [["mes", "no_mes", "em_12_meses"]]
            .rename(columns={
                "mes": "Mês",
                "no_mes": "No mês",
                "em_12_meses": "Em 12 meses",
            })
        )
        return render.DataGrid(ultimos, width="100%", height="auto")

    # O assistente é criado aqui dentro para cada visitante ter a sua própria
    # conversa. A ChatAuto escolhe o provedor pelo texto que está em "modelo".
    assistente = ChatAuto(modelo, system_prompt=instrucoes)
    conversa = Chat("conversa", history=False)

    # "async" e "await" deixam o painel livre enquanto esperamos o modelo.
    # yield entrega a resposta em pedaços, e ela aparece aos poucos na tela.
    async def gerar_resposta(pergunta):
        try:
            # Desiste depois de 60 segundos, para ninguém esperar sem fim
            async with asyncio.timeout(60):
                async for pedaco in await assistente.stream_async(pergunta):
                    yield pedaco
        except Exception as erro:
            # O detalhe vai para o terminal; quem usa o painel vê só o aviso
            print(f"Erro no assistente: {type(erro).__name__}: {erro}")
            yield (
                "Não consegui obter a resposta agora. O modelo pode estar "
                "sobrecarregado: tente de novo em alguns minutos."
            )

    # Roda a cada pergunta enviada
    @conversa.on_user_submit
    async def responder(pergunta: str):
        await conversa.append_message_stream(gerar_resposta(pergunta))


# --- 6. Juntar a página e o servidor --------------------------------
app = App(pagina, servidor)

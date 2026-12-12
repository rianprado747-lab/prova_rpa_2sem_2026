import asyncio
import logging
import time
import httpx

from config import settings

async def buscar_cotacao_moeda(
        client: httpx.AsyncClient,
        moeda: str,
        base_url: str,
        logger: logging.Logger,
) -> tuple[str, float]:
    '''
    Consulta GET /api/cotacao/<MOEDA>-BRL de forma assíncrona e retorna
    (moeda, bid)
    '''
    moeda_limpa=moeda.strip().upper()
    if moeda_limpa == 'BRL':
        return 'BRL', 1.0

    url = f'{base_url.rstrip("/")}/{moeda_limpa}-BRL'#Remove a / caso tiver no final da URl
    logger.info(f'Consultando cotação assíncrona: {url}')

    resposta = await client.get(url)# suspende a tarefa enquanto o servidor espera 1 segundo 
    #permitindo outro requisicao HTTP inicie no mesmo instante
    if resposta.status_code != 200:
        raise RuntimeError(
            f'Falha HTTP{resposta.status_code} ao consultar cotação de {moeda_limpa}'
        )

    dados = resposta.json()
    chave = f'{moeda_limpa}BRL'
    if chave not in dados or 'bid' not in dados[chave]:
        raise ValueError(f'Reposta inesperada da API de cotação para {moeda_limpa}: {dados}')

    bid = float(dados[chave]['bid'])
    if bid <= 0:
        raise ValueError(f'Cotação inválida ({bid}) retornada para {moeda_limpa}')

    return moeda_limpa, bid

async def obter_cotacoes_pararelas(
        moedas: list[str],
        logger: logging.Logger,
) -> dict[str, float]:
    '''
    Dispara todas as consultas de moeda em paralelo via asyncio,gather 
    '''
    inicio = time.perf_counter()
    cotacoes: dict[str, float] = {'BRL': 1.0}

    moedas_estrangeiras = sorted(
        {m.strip().upper() for m in moedas if m and m.strip().upper() != 'BRL'}
    )
    if not moedas_estrangeiras:
        return cotacoes

    headers = {'User-Agent': f'{settings.BOT_NAME}/1.0 (RA {settings.RA})'}
    async with httpx.AsyncClient(
        timeout=settings.TIMEOUT_SEGUNDOS,
        headers=headers,
    ) as client:
        tarefas = [
            buscar_cotacao_moeda(client, moeda, settings.COTACAO_API_URL, logger)
            for moeda in moedas_estrangeiras
        ]
        resultados = await asyncio.gather(*tarefas)

    for moeda, valor_bid in resultados:
        cotacoes[moeda] = valor_bid

    duracao = time.perf_counter() - inicio
    logger.info(
        f'Cotacoes obtidas em paralelo ({duracao:.2f}s): {cotacoes}'
    )
    return cotacoes

def obter_cotacoes(
        logger: logging.Logger,
        moedas: list[str] | None = None,
) -> dict[str, float]:
    '''
    Ponto de entrada síncrono para ser chamado pelo módulo de faturas.
    '''
    lista_moedas = moedas if moedas is not None else ['USD', 'EUR']
    return asyncio.run(obter_cotacoes_pararelas(lista_moedas, logger))

if __name__ == '__main__':
    from modules.logger import configurar_logger

    log = configurar_logger()
    resultado = obter_cotacoes(log, ['USD', 'EUR'])
    print('Resultado:', resultado)
import csv
import logging
import re
import time
from pathlib import Path
from urllib.parse import urljoin #Resolve links relativos de paginação.
from urllib.robotparser import RobotFileParser#Usada para interpretar regras Disallow e Crawl-delay do robots.txt

import requests#para requisições http
from bs4 import BeautifulSoup#Navegar pela DOM

from config import settings#configurações tipadas


def normalizar_preco(preco_bruto: str) -> str:
    """Converte 'R$ 1.249,90' em '1249.90' (2 casas decimais com ponto)."""
    limpo = re.sub(r"[^\d,.-]", "", preco_bruto).strip()
    if "," in limpo:
        limpo = limpo.replace(".", "").replace(",", ".")
    return f"{float(limpo):.2f}"


def extrair_produtos_pagina(html: str) -> list[dict[str, str]]:
    """Extrai os cards de produto de uma página HTML do catálogo."""
    soup = BeautifulSoup(html, "html.parser")#Transforma a string HTML em uma arvore pesquisavel 
    produtos: list[dict[str, str]] = []

    for card in soup.select("article.produto-card"):
        sku_el = card.select_one("span.sku")
        nome_el = card.select_one("h3.produto-nome")
        fornecedor_el = card.select_one("span.fornecedor")

        if not sku_el or not nome_el or not fornecedor_el:
            continue

        sku = sku_el.get_text(strip=True)
        nome = " ".join(nome_el.get_text().split())
        fornecedor = " ".join(fornecedor_el.get_text().split())

        promo_el = card.select_one("span.preco--promocional")
        if promo_el is not None:
            preco_bruto = promo_el.get_text(strip=True)
            em_promocao = "sim"
        else:
            regular_el = card.select_one("span.preco--regular")
            preco_bruto = regular_el.get_text(strip=True) if regular_el else "0,00"
            em_promocao = "nao"

        produtos.append(
            {
                "sku": sku,
                "nome": nome,
                "fornecedor": fornecedor,
                "preco": normalizar_preco(preco_bruto),
                "em_promocao": em_promocao,
            }
        )

    return produtos


def ler_robots_txt(url_base: str, user_agent: str) -> tuple[RobotFileParser, float]:
    """Lê e interpreta o /robots.txt, retornando o parser e o Crawl-delay."""
    robots_url = urljoin(url_base, "/robots.txt")
    rp = RobotFileParser()
    rp.set_url(robots_url)

    resp = requests.get(
        robots_url,
        headers={"User-Agent": user_agent},
        timeout=settings.TIMEOUT_SEGUNDOS,
    )
    if resp.status_code == 200:
        rp.parse(resp.text.splitlines())
    else:
        rp.allow_all = True

    delay_raw = rp.crawl_delay(user_agent)
    crawl_delay = float(delay_raw) if delay_raw is not None else 1.0
    return rp, crawl_delay


def executar_catalogo(logger: logging.Logger) -> list[dict[str, str]]:
    """Raspa todas as páginas públicas do catálogo respeitando /robots.txt."""
    url_atual: str | None = settings.CATALOGO_URL
    user_agent = f"{settings.BOT_NAME}/1.0 (RA {settings.RA})"
    headers = {"User-Agent": user_agent}

    rp, crawl_delay = ler_robots_txt(url_atual, user_agent)
    logger.info(f"robots.txt validado | Crawl-delay configurado: {crawl_delay}s")

    todos_produtos: list[dict[str, str]] = []
    pagina = 1

    while url_atual:
        if not rp.can_fetch(user_agent, url_atual):
            logger.warning(f"Acesso bloqueado pelo robots.txt: {url_atual}")
            break

        logger.info(f"Raspando página {pagina} do catálogo: {url_atual}")
        resp = requests.get(
            url_atual,
            headers=headers,
            timeout=settings.TIMEOUT_SEGUNDOS,
        )

        if resp.status_code != 200:
            raise RuntimeError(
                f"Falha HTTP {resp.status_code} ao acessar página {pagina} ({url_atual})"
            )

        resp.encoding = "utf-8"
        produtos_pagina = extrair_produtos_pagina(resp.text)
        todos_produtos.extend(produtos_pagina)
        logger.info(f"Página {pagina}: {len(produtos_pagina)} produtos extraídos.")

        soup = BeautifulSoup(resp.text, "html.parser")
        link_proxima = soup.select_one("nav.paginacao a.proxima")

        if link_proxima and link_proxima.get("href"):
            url_atual = urljoin(url_atual, str(link_proxima["href"]))
            pagina += 1
            if crawl_delay > 0:
                time.sleep(crawl_delay)
        else:
            url_atual = None

    todos_produtos.sort(key=lambda item: item["sku"])

    caminho_saida: Path = settings.DIR_SAIDA / "catalogo.csv"
    caminho_saida.parent.mkdir(parents=True, exist_ok=True)

    colunas = ["sku", "nome", "fornecedor", "preco", "em_promocao"]
    with caminho_saida.open(mode="w", encoding="utf-8", newline="") as arquivo:
        escritor = csv.DictWriter(
            arquivo,
            fieldnames=colunas,
            delimiter=",",
            lineterminator="\n",
        )
        escritor.writeheader()
        escritor.writerows(todos_produtos)

    logger.info(f"Catálogo concluído: {len(todos_produtos)} produtos salvos em {caminho_saida}.")
    return todos_produtos
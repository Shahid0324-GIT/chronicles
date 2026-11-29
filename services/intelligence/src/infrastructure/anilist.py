"""AniList's public API, asked only for a story's pictures.

Its terms allow free non-commercial use and forbid mass collection or using it as a data
store, so one story is looked up at a time and only picture addresses are kept.
"""

from typing import Any

import httpx
from pydantic import ValidationError

from src.application.illustration import Figure, Picture, Work
from src.application.research import SourceRejected
from src.infrastructure.sources import USER_AGENT

ENDPOINT = "https://graphql.anilist.co"
SITE = "https://anilist.co/"
CHARACTER_PAGES = 2
WORKS = """query($search:String){ Page(perPage:6){ media(search:$search, sort:SEARCH_MATCH){
  id type format genres startDate{year} title{romaji english native} siteUrl
  bannerImage
  coverImage{extraLarge large color} } } }"""
FIGURES = """query($id:Int,$page:Int){ Media(id:$id){
  characters(sort:[ROLE,RELEVANCE], perPage:25, page:$page){ pageInfo{hasNextPage}
  nodes{ name{full native alternative} image{large} siteUrl } } } }"""


def _picture(url: Any, page: Any) -> Picture | None:
    """A picture only when both addresses are ones the app may use."""
    if not isinstance(url, str) or not isinstance(page, str) or url.endswith("default.jpg"):
        return None
    try:
        return Picture(url=url, page=page, credit="AniList")
    except ValidationError:
        return None


class AniList:
    def __init__(self, transport: httpx.AsyncBaseTransport | None = None) -> None:
        self.transport = transport

    async def _ask(self, query: str, variables: dict[str, Any]) -> dict[str, Any]:
        try:
            async with httpx.AsyncClient(
                transport=self.transport, timeout=30, trust_env=False
            ) as client:
                response = await client.post(
                    ENDPOINT,
                    json={"query": query, "variables": variables},
                    headers={"User-Agent": USER_AGENT},
                )
            if response.status_code == 429:
                raise SourceRejected("source_rate_limited")
            response.raise_for_status()
            data = response.json()["data"]
        except (httpx.HTTPError, KeyError, TypeError, ValueError):
            raise SourceRejected("source_unavailable") from None
        if not isinstance(data, dict):
            raise SourceRejected("source_unavailable")
        return data

    async def works(self, story: str) -> list[Work]:
        data = await self._ask(WORKS, {"search": story[:100]})
        found = []
        for media in (data.get("Page") or {}).get("media") or []:
            titles = [t for t in (media.get("title") or {}).values() if t]
            cover = media.get("coverImage") or {}
            page = media.get("siteUrl")
            year = (media.get("startDate") or {}).get("year")
            colour = str(cover.get("color") or "")
            found.append(
                Work(
                    id=media["id"],
                    titles=titles,
                    about=f"{media.get('type')} {media.get('format')} {year}",
                    cover=_picture(cover.get("extraLarge") or cover.get("large"), page),
                    banner=_picture(media.get("bannerImage"), page),
                    colour=colour if len(colour) == 7 else "",
                    genres=[str(g) for g in media.get("genres") or []],
                )
            )
        return found

    async def figures(self, work: int) -> list[Figure]:
        found: list[Figure] = []
        for number in range(1, CHARACTER_PAGES + 1):
            data = await self._ask(FIGURES, {"id": work, "page": number})
            characters = (data.get("Media") or {}).get("characters") or {}
            for node in characters.get("nodes") or []:
                name = node.get("name") or {}
                names = [name.get("full"), name.get("native"), *(name.get("alternative") or [])]
                picture = _picture((node.get("image") or {}).get("large"), node.get("siteUrl"))
                if picture and any(names):
                    found.append(Figure(names=[n for n in names if n][:12], picture=picture))
            if not (characters.get("pageInfo") or {}).get("hasNextPage"):
                break
        return found

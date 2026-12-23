from .base import FeedReader, RawItem, ReaderError, ReadResult
from .json_api import JSONAPIReader
from .rss import RSSReader

READERS: dict[str, FeedReader] = {"rss": RSSReader(), "json_api": JSONAPIReader()}


def reader_for(kind: str) -> FeedReader:
    return READERS[kind]


__all__ = ["FeedReader", "RawItem", "ReaderError", "ReadResult", "reader_for"]

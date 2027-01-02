"""Websites that are read in a way of their own. One more is a module and a line here."""

from groot.servers.pages.reader import Site
from groot.servers.pages.sites.github import GitHub
from groot.servers.pages.sites.youtube import YouTube

SITES: tuple[Site, ...] = (YouTube(), GitHub())

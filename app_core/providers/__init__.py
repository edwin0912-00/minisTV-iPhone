"""Pluggable source providers for minisTV (catalogue metadata, alternative HLS servers, pacing).

Rules for every provider: stdlib only, no logins/cookies in the repo, never solve or bypass a challenge
(CAPTCHA, Cloudflare, Anubis): a challenge pauses that host and is reported to the user.
"""

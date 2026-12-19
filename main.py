#!/usr/bin/env python3
# Co-Authored-By: Antigravity Agent
#
# **    May you do good and not evil.
# **    May you find forgiveness for yourself and forgive others.
# **    May you share freely, never taking more than you give.

"""Standalone entry point for running repo-brief from the repository root."""

from __future__ import annotations

import sys

from repo_brief.cli import main

if __name__ == "__main__":
    sys.exit(main())

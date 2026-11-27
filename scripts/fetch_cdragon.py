#!/usr/bin/env python3
"""Fetch CommunityDragon static data per patch (see c9data.sources.cdragon.fetch)."""

import sys

from c9data.sources.cdragon.fetch import main

if __name__ == "__main__":
    sys.exit(main())

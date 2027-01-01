# Copyright 2026 PartialLaugh - https://github.com/NoPaycheque/DataLink
# SPDX-License-Identifier: Apache-2.0   (see LICENSE and NOTICE)
"""DataLink - an unofficial companion app for Star Citizen."""

APP_NAME = "DataLink"
TAGLINE = "an unofficial companion app for Star Citizen"
# The app was "SC DataLink" until 0.30.1. The data folder keeps that name, so nobody's data has to move.
APP_SLUG = "SCDataLink"                      # data folder (%LOCALAPPDATA%\SCDataLink)
OLD_SLUGS = ["VerseLedger", "SCCompanion"]   # data folders from earlier names, moved over on first start
__version__ = "0.30.1"

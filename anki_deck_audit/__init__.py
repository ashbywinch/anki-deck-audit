"""Audit Anki decks for grammar-coverage gaps and weak spots.

Talks to a running Anki through the AnkiConnect add-on, analyzes the
Russian text of each note with pymorphy3, and renders a markdown report
of coverage gaps, thin combinations, and review-performance hotspots.
"""

__version__ = "0.1.0"

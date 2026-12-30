"""Swing and Intraday characterization tests for Stage 0.3.

These tests record CURRENT production behavior. Known bugs are labeled
explicitly (docstrings, comments, assertions) so later stages can change
them deliberately. Each bot runs in its own subprocess because the bots
share module names (config, market_data, risk_engine, paper_db, ...).
"""

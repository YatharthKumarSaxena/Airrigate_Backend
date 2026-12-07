"""
Bootstrap Package.

This package implements the disciplined startup sequence adapted from the reference
architecture: loading environment variables, applying safe non-secret defaults,
and validating required configuration before the FastAPI application or database
layer is initialized.
"""

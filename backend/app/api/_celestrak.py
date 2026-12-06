"""Shared error-translation helper for live CelesTrak GP fetches."""

from fastapi import HTTPException
import httpx


async def load_space_objects(fetcher):
    """Run a CelesTrak catalog fetch and translate upstream failures to HTTP 503."""
    try:
        return await fetcher()
    except httpx.HTTPError as exc:
        raise HTTPException(
            status_code=503,
            detail=f"CelesTrak space-object catalog unavailable: {exc}",
        ) from exc
    except (ValueError, KeyError, TypeError) as exc:
        raise HTTPException(
            status_code=503,
            detail=f"CelesTrak returned an unexpected catalog format: {exc}",
        ) from exc

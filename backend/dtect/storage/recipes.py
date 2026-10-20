"""Recipe files: one JSON per transformer in recipes/<transformer_id>.json."""
from __future__ import annotations

import json
from pathlib import Path
from typing import List

from dtect import config
from dtect.domain.recipe import Recipe, is_valid_id
from dtect.domain.sequence import build_steps, validate_recipe


class RecipeNotFound(KeyError):
    pass


def _path(transformer_id: str) -> Path:
    if not is_valid_id(transformer_id):
        raise ValueError(f"Invalid transformer id '{transformer_id}'")
    return config.RECIPES_DIR / f"{transformer_id}.json"


def list_recipes() -> List[dict]:
    """Summaries for the picker, sorted by name. Broken files are listed with an error."""
    out = []
    config.RECIPES_DIR.mkdir(parents=True, exist_ok=True)
    for f in sorted(config.RECIPES_DIR.glob("*.json")):
        try:
            r = Recipe.model_validate_json(f.read_text("utf-8"))
            if r.transformer_id != f.stem:
                raise ValueError(f"file name {f.name} does not match its ID '{r.transformer_id}'")
            out.append({
                "transformer_id": r.transformer_id, "name": r.name, "type": r.type,
                "rated_power_va": r.rated_power_va, "supply_level": r.test.supply_level,
                "windings": len(r.windings), "steps": len(build_steps(r)),
                "problems": sum(1 for i in validate_recipe(r) if i.level == "error"),
                "modified": f.stat().st_mtime, "error": None,
            })
        except Exception as exc:
            out.append({"transformer_id": f.stem, "name": f.stem, "error": str(exc)})
    return sorted(out, key=lambda x: x["name"].lower())


def load_recipe(transformer_id: str) -> Recipe:
    p = _path(transformer_id)
    if not p.exists():
        raise RecipeNotFound(transformer_id)
    return Recipe.model_validate_json(p.read_text("utf-8"))


def save_recipe(recipe: Recipe) -> Recipe:
    p = _path(recipe.transformer_id)
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_suffix(".tmp")
    tmp.write_text(json.dumps(recipe.to_json(), indent=2, ensure_ascii=False), "utf-8")
    tmp.replace(p)
    return recipe


def delete_recipe(transformer_id: str) -> None:
    p = _path(transformer_id)
    if not p.exists():
        raise RecipeNotFound(transformer_id)
    p.unlink()

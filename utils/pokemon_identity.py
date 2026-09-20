from __future__ import annotations

import hashlib

POKEMON_PERSONALITIES = (
    "adventurous", "affectionate", "bold", "calm", "clever", "competitive",
    "curious", "gentle", "loyal", "mischievous", "playful", "proud",
    "protective", "shy", "sleepy", "stoic", "stubborn", "energetic",
)

POKEMON_TEMPERAMENTS = (
    "social", "independent", "competitive", "easygoing", "watchful", "high-energy",
)

RARITY_RESEARCH_XP = {
    "common": 1,
    "uncommon": 2,
    "rare": 4,
    "epic": 7,
    "legendary": 15,
    "mythical": 20,
}


def pokemon_identity_traits(community_id: int, owner_id: int, uid: int) -> tuple[str, str]:
    """Return stable personality traits for one permanent Pokémon identity."""
    digest = hashlib.sha256(
        f"{int(community_id)}:{int(owner_id)}:{int(uid)}".encode("utf-8")
    ).digest()
    personality = POKEMON_PERSONALITIES[digest[0] % len(POKEMON_PERSONALITIES)]
    temperament = POKEMON_TEMPERAMENTS[digest[1] % len(POKEMON_TEMPERAMENTS)]
    return personality, temperament

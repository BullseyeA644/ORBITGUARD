"""Manually maintained, conservative same-assembly screening exclusions.

Entries are based on known assembled station modules in the prototype sample.
Do not infer assembly membership from a zero miss distance or shared OMM.
Review membership against authoritative spacecraft status before real-world use.
"""

from itertools import combinations

# Prototype seed data. A future database can store time-valid assembly membership.
ASSEMBLIES: dict[str, frozenset[int]] = {
    "ISS": frozenset({25544, 36086, 49044}),
    "TIANGONG": frozenset({48274, 53239, 54216}),
}


def assembly_for(norad_id: int) -> str | None:
    """Return a known assembly ID or None when membership is unknown."""
    for assembly_id, members in ASSEMBLIES.items():
        if norad_id in members:
            return assembly_id
    return None


def same_assembly(norad_id_a: int, norad_id_b: int) -> bool:
    """Exclude only distinct, explicitly catalogued members of the same assembly."""
    assembly = assembly_for(norad_id_a)
    return norad_id_a != norad_id_b and assembly is not None and assembly == assembly_for(norad_id_b)


def excluded_pairs_for(space_objects) -> set[frozenset[int]]:
    """Build pairwise exclusions for objects present in this screening run."""
    present_ids = {obj.norad_id for obj in space_objects}
    return {
        frozenset((first, second))
        for members in ASSEMBLIES.values()
        for first, second in combinations(sorted(members & present_ids), 2)
    }

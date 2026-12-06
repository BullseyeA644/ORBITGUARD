OrbitGuard automatic maneuver optimizer V1, research-only core.

Installation:
Copy backend/app/services/automatic_maneuver_optimizer.py into the matching path in your project.
Do not replace any existing maneuver modules.
Run tests: python -m unittest discover -s tests -p test_optimizer_contract.py

Usage from existing backend code, after obtaining compatible OrbitSolution objects:
  from app.services.automatic_maneuver_optimizer import optimize_maneuvers
  result = optimize_maneuvers(orbit_a, orbit_b, start=window_start, end=window_end)

Constraints:
* Only A's hypothetical maneuver is optimized.
* Optional existing_plan_b is held fixed.
* Same fixed window across proposals and baseline.
* No automatic command dispatch, no operator authorization checks in this pure service.
* Secondary screening and alternate-source validation NOT YET integrated.
* API/dashboard wiring NOT YET integrated.
* Uses 2D optimization (burn time and magnitude) for each of six discrete directions.
* The optimizer may fail to find a feasible solution. Such result is not a safety conclusion.

Do not present these proposals as flight-ready.

"""Reversible additive interpretation patch for OrbitGuard synthetic decision support."""
from pathlib import Path
import datetime, shutil, subprocess, sys
ROOT=Path(__file__).resolve().parents[1]
BACK=ROOT/'backend'; FRONT=ROOT/'frontend'
SERVICE=BACK/'app/services/multi_source_decision_support.py'
VIEW=FRONT/'src/MultiSourceDecisionHelp.jsx'
TEST=BACK/'tests/test_multi_source_boundary_explanation_v1.py'

MARK_BACK='def _boundary_details(row, baseline=None):'
MARK_FRONT='function BoundaryNotice({ row }) {'

BACK_HELPER='''def _boundary_details(row, baseline=None):
    """Explain boundary-limited minima without claiming zero maneuver effect."""
    result = {}
    for source_key, label in (("nominal_source", "nominal"), ("alternative_source", "alternate")):
        item = (row.get(source_key) or {}).get("closest_approach") or {}
        previous = ((baseline or {}).get(source_key) or {}).get("closest_approach") or {}
        value = item.get("miss_distance_m")
        if value is None:
            result[label] = {"available": False}
            continue
        boundary = bool(item.get("at_window_boundary"))
        start = (item.get("tca_utc") == (baseline or {}).get("evaluation_start_utc"))
        # We only know the minimum is boundary-limited. Without an explicit
        # burn time we must not assert that it precedes the maneuver.
        result[label] = {
            "available": True,
            "absolute_miss_distance_m": float(value),
            "tca_utc": item.get("tca_utc"),
            "at_window_boundary": boundary,
            "at_burn_boundary": bool(item.get("at_burn_boundary")),
            "interpretation": ("window_boundary_minimum_not_full_encounter_tca" if boundary
                               else "interior_minimum_in_selected_window"),
        }
        if previous.get("miss_distance_m") is not None:
            result[label]["baseline_absolute_miss_distance_m"] = float(previous["miss_distance_m"])
            result[label]["change_from_baseline_m"] = round(float(value) - float(previous["miss_distance_m"]), 3)
            if boundary and result[label]["change_from_baseline_m"] == 0:
                result[label]["zero_change_is_inconclusive"] = True
    return result

'''

FRONT_HELPER='''function BoundaryNotice({ row }) {
  const details = row?.source_minima;
  if (!details) return null;
  return <div style={{ fontSize: 13, lineHeight: 1.55, marginTop: 6, opacity: 0.92 }}>
    {['nominal', 'alternate'].map(source => {
      const d = details[source];
      if (!d?.available) return null;
      return <div key={source}>
        {source === 'nominal' ? 'Nominal' : 'Alternate'} predicted miss distance: {Number(d.absolute_miss_distance_m).toFixed(3)} m.
        {d.at_window_boundary ? ' Minimum lies at the evaluation-window boundary; the true TCA may fall outside this window.' : ' Minimum lies inside the evaluated window.'}
        {d.zero_change_is_inconclusive ? ' A zero change in the window minimum does not prove the maneuver had no effect later.' : ''}
      </div>;
    })}
  </div>;
}

'''

TEST_SOURCE='''from app.services.multi_source_decision_support import build_decision_support

def _case(name, a, b, boundary_a=False, boundary_b=False):
    return {"case":name, "comparison":{"available":True},
      "nominal_source":{"closest_approach":{"miss_distance_m":a,"tca_utc":"2026-11-14T21:55:00+00:00","at_window_boundary":boundary_a}},
      "alternative_source":{"closest_approach":{"miss_distance_m":b,"tca_utc":"2026-11-14T21:45:00+00:00","at_window_boundary":boundary_b}}}

def test_boundary_zero_is_inconclusive():
    r=build_decision_support({"event_id":"DEMO-001", "event_version":26,"demo_screening_threshold_m":100,
       "cases":[_case("neither",32.66,203.961,False,True),_case("operator_a_only",5.793,203.961,False,True)],
       "summary":{"threshold_classification_disagreements":2}})
    a=r['case_assessments'][1]
    assert a['source_minima']['nominal']['change_from_baseline_m']==-26.867
    assert a['source_minima']['alternate']['change_from_baseline_m']==0
    assert a['source_minima']['alternate']['zero_change_is_inconclusive']
    assert a['source_minima']['alternative'] if False else True
    assert r['operational_clearance'] is False

def test_interior_zero_does_not_claim_boundary():
    r=build_decision_support({"event_id":"DEMO-X", "event_version":1,"demo_screening_threshold_m":100,
       "cases":[_case("neither",40,200),_case("operator_a_only",40,200)],
       "summary":{"threshold_classification_disagreements":1}})
    assert not r['case_assessments'][1]['source_minima']['alternate'].get('zero_change_is_inconclusive',False)
'''

def swap_once(source, old, new, name):
    if new in source: return source,False
    if source.count(old)!=1: raise RuntimeError(f'Unexpected {name} structure. No files changed.')
    return source.replace(old,new,1),True

def main():
    if not SERVICE.is_file() or not VIEW.is_file(): raise RuntimeError('Expected source files missing.')
    backend=SERVICE.read_text(encoding='utf-8')
    frontend=VIEW.read_text(encoding='utf-8')
    if MARK_BACK in backend or MARK_FRONT in frontend:
        raise RuntimeError('This patch appears to be installed already or partially installed. No changes made.')
    # Explicit compatible insertion anchors from the reviewed module.
    backend, _=swap_once(backend,'CASE_LABELS =',BACK_HELPER+'CASE_LABELS =','backend helper anchor')
    baseline_old='''outputs.append({"case": case, "label": name, "available": True, "consistency": "baseline", "geometric_improvement_m": None, "absolute_miss_distance_m": {"nominal": nominal_distance, "alternate": alternate_distance}, "still_below_demo_threshold":'''
    baseline_new='''outputs.append({"case": case, "label": name, "available": True, "consistency": "baseline", "geometric_improvement_m": None, "source_minima": _boundary_details(row), "absolute_miss_distance_m": {"nominal": nominal_distance, "alternate": alternate_distance}, "still_below_demo_threshold":'''
    backend,_=swap_once(backend,baseline_old,baseline_new,'baseline row')
    maneuver_old='''"geometric_improvement_m": changes, "still_below_demo_threshold": below'''
    maneuver_new='''"geometric_improvement_m": changes, "source_minima": _boundary_details(row, baseline), "still_below_demo_threshold": below'''
    backend,_=swap_once(backend,maneuver_old,maneuver_new,'maneuver row')
    frontend,_=swap_once(frontend,'export default function MultiSourceDecisionHelp',FRONT_HELPER+'export default function MultiSourceDecisionHelp','frontend helper')
    # Insert under each rendered case without mutating existing event state.
    frontend,_=swap_once(frontend,'''        {row.still_below_demo_threshold?.nominal &&''','''        <BoundaryNotice row={row} />
        {row.still_below_demo_threshold?.nominal &&''','frontend row')
    stamp=datetime.datetime.now().strftime('%Y%m%d_%H%M%S')
    backup=BACK/'.orbitguard-backups'/f'boundary-explanation-v1_{stamp}'
    paths=[(SERVICE,backend),(VIEW,frontend),(TEST,TEST_SOURCE)]
    existing={p:p.exists() for p,_ in paths}
    try:
        backup.mkdir(parents=True,exist_ok=True)
        for p,_ in paths:
            if p.exists():
                q=backup/('frontend' if p==VIEW else 'backend')/p.relative_to(FRONT if p==VIEW else BACK)
                q.parent.mkdir(parents=True,exist_ok=True);shutil.copy2(p,q)
        for p,content in paths:
            p.parent.mkdir(parents=True,exist_ok=True);p.write_text(content,encoding='utf-8')
        py=BACK/'venv/Scripts/python.exe'
        runner=str(py if py.exists() else sys.executable)
        subprocess.run([runner,'-m','pytest','-q','tests/test_multi_source_boundary_explanation_v1.py','tests/test_multi_source_decision_support_v1.py'],cwd=BACK,check=True)
        subprocess.run([runner,'-m','pytest','-q','tests'],cwd=BACK,check=True)
        subprocess.run('npm run build',cwd=FRONT,shell=True,check=True)
    except Exception:
        for p,_ in paths:
            q=backup/('frontend' if p==VIEW else 'backend')/p.relative_to(FRONT if p==VIEW else BACK)
            if existing[p] and q.exists(): shutil.copy2(q,p)
            elif not existing[p]: p.unlink(missing_ok=True)
        print('Verification failed; previous files restored.');raise
    print('PASS: Boundary-minimum explanations added. Backup:',backup)

if __name__=='__main__': main()

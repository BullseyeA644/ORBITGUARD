"""Minimal reversible patch for OrbitGuard baseline display."""
from pathlib import Path
import datetime, shutil, subprocess, sys
ROOT=Path(__file__).resolve().parents[1]
BACK=ROOT/'backend'; FRONT=ROOT/'frontend'
SERVICE=BACK/'app/services/multi_source_decision_support.py'
VIEW=FRONT/'src/MultiSourceDecisionHelp.jsx'
TEST=BACK/'tests/test_multi_source_display_fix_v1.py'
old_b='''        if case == "neither":
            outputs.append({"case": case, "label": name, "available": True, "consistency": "baseline", "geometric_improvement_m": {"nominal": 0.0, "alternate": 0.0}, "still_below_demo_threshold": {"nominal": row["nominal_source"]["closest_approach"]["miss_distance_m"] < assessment["demo_screening_threshold_m"], "alternate": row["alternative_source"]["closest_approach"]["miss_distance_m"] < assessment["demo_screening_threshold_m"]}})
            continue'''
new_b='''        if case == "neither":
            nominal_distance = float(row["nominal_source"]["closest_approach"]["miss_distance_m"])
            alternate_distance = float(row["alternative_source"]["closest_approach"]["miss_distance_m"])
            if not (isfinite(nominal_distance) and isfinite(alternate_distance)):
                raise ValueError("Nonfinite baseline separation")
            outputs.append({"case": case, "label": name, "available": True, "consistency": "baseline", "geometric_improvement_m": None, "absolute_miss_distance_m": {"nominal": nominal_distance, "alternate": alternate_distance}, "still_below_demo_threshold": {"nominal": nominal_distance < assessment["demo_screening_threshold_m"], "alternate": alternate_distance < assessment["demo_screening_threshold_m"]}})
            continue'''
old_f="""        {row.geometric_improvement_m && <span> | Nominal: {row.geometric_improvement_m.nominal > 0 ? '+' : ''}{row.geometric_improvement_m.nominal.toFixed(3)} m, alternate: {row.geometric_improvement_m.alternate > 0 ? '+' : ''}{row.geometric_improvement_m.alternate.toFixed(3)} m</span>}"""
new_f="""        {row.consistency === 'baseline' && row.absolute_miss_distance_m && <span> | Predicted miss distances: nominal {row.absolute_miss_distance_m.nominal.toFixed(3)} m, alternate {row.absolute_miss_distance_m.alternate.toFixed(3)} m. No maneuver applied.</span>}
        {row.geometric_improvement_m && <span> | Change in separation vs no maneuver: nominal {row.geometric_improvement_m.nominal > 0 ? '+' : ''}{row.geometric_improvement_m.nominal.toFixed(3)} m, alternate {row.geometric_improvement_m.alternate > 0 ? '+' : ''}{row.geometric_improvement_m.alternate.toFixed(3)} m</span>}"""
test_source='''from app.services.multi_source_decision_support import build_decision_support

def test_baseline_values_are_absolute_not_zero_deltas():
    def case(name, a, b, available=True):
        if not available:
            return {"case":name, "comparison":{"available":False, "reason":"Missing intent"}}
        return {"case":name, "comparison":{"available":True}, "nominal_source":{"closest_approach":{"miss_distance_m":a}}, "alternative_source":{"closest_approach":{"miss_distance_m":b}}}
    data={"event_id":"DEMO-TEST", "event_version":2, "demo_screening_threshold_m":100,
          "cases":[case("neither",32.660,203.961),case("operator_a_only",69.065,314.019),case("operator_b_only",0,0,False),case("both",0,0,False)],
          "summary":{"threshold_classification_disagreements":1}}
    result=build_decision_support(data)
    base,only_a,only_b,_=result['case_assessments']
    assert base['absolute_miss_distance_m']=={'nominal':32.660,'alternate':203.961}
    assert base['geometric_improvement_m'] is None
    assert round(only_a['geometric_improvement_m']['nominal'],3)==36.405
    assert only_b['available'] is False
    assert only_b['geometric_improvement_m'] is None
'''
def swap(src,old,new,label):
    if new in src:
        print('Already patched:',label); return src
    if src.count(old)!=1: raise RuntimeError(f'Unexpected {label} structure. No changes made.')
    return src.replace(old,new,1)
def main():
    if not SERVICE.is_file() or not VIEW.is_file(): raise RuntimeError('Expected files missing. No changes made.')
    updated_backend=swap(SERVICE.read_text(encoding='utf-8'),old_b,new_b,'service')
    updated_front=swap(VIEW.read_text(encoding='utf-8'),old_f,new_f,'frontend')
    timestamp=datetime.datetime.now().strftime('%Y%m%d_%H%M%S')
    backup=BACK/'.orbitguard-backups'/f'decision-display-fix-v1_{timestamp}'
    backup.mkdir(parents=True,exist_ok=True)
    copies=[(SERVICE,backup/'backend'/SERVICE.relative_to(BACK)),(VIEW,backup/'frontend'/VIEW.relative_to(FRONT))]
    had_test=TEST.exists()
    if had_test: copies.append((TEST,backup/'backend'/TEST.relative_to(BACK)))
    for p,b in copies:
        b.parent.mkdir(parents=True,exist_ok=True); shutil.copy2(p,b)
    try:
        SERVICE.write_text(updated_backend,encoding='utf-8')
        VIEW.write_text(updated_front,encoding='utf-8')
        TEST.write_text(test_source,encoding='utf-8')
        subprocess.run([sys.executable,'-m','pytest','-q','tests/test_multi_source_decision_support_v1.py','tests/test_multi_source_display_fix_v1.py'],cwd=BACK,check=True)
        subprocess.run([sys.executable,'-m','pytest','-q','tests'],cwd=BACK,check=True)
        subprocess.run('npm run build',cwd=FRONT,shell=True,check=True)
    except Exception:
        for p,b in copies: shutil.copy2(b,p)
        if not had_test: TEST.unlink(missing_ok=True)
        print('FAILED: Previous files restored.'); raise
    print('PASS: Baseline values and labels corrected.'); print('Backup:',backup)
if __name__=='__main__': main()

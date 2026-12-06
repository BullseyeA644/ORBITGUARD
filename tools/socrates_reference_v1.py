"""Read-only SOCRATES Plus reference capture. No OrbitGuard predictions are claimed.

Use: python tools/socrates_reference_v1.py --fetch
     python tools/socrates_reference_v1.py --csv path/to/sort-minRange.csv
"""
import argparse
import csv
from datetime import datetime, timezone
from hashlib import sha256
import io
import json
from pathlib import Path
import sys
from urllib.request import Request, urlopen

URL = 'https://celestrak.org/SOCRATES/sort-minRange.csv'
HEADERS = ('NORAD_CAT_ID_1','OBJECT_NAME_1','DSE_1','NORAD_CAT_ID_2','OBJECT_NAME_2','DSE_2','TCA','TCA_RANGE','TCA_RELATIVE_SPEED','MAX_PROB','DILUTION')

def parse_csv(data):
    try: text = data.decode('utf-8-sig')
    except UnicodeDecodeError as e: raise ValueError('SOCRATES CSV must be UTF-8') from e
    reader = csv.DictReader(io.StringIO(text, newline=''))
    if not reader.fieldnames or tuple(x.strip() for x in reader.fieldnames) != HEADERS:
        raise ValueError(f'Unexpected SOCRATES schema: {reader.fieldnames}')
    rows = []
    for index,row in enumerate(reader,2):
        try:
            a = int(row['NORAD_CAT_ID_1']); b = int(row['NORAD_CAT_ID_2'])
            if a <= 0 or b <= 0 or a == b: raise ValueError('invalid pair')
            sep = float(row['TCA_RANGE']); speed = float(row['TCA_RELATIVE_SPEED'])
            import math
            if not all(math.isfinite(v) and v>=0 for v in (sep,speed)): raise ValueError('non-finite/negative values')
            tca = row['TCA'].strip()
            # Validate date, retaining original text for the archived reference.
            datetime.fromisoformat(tca.replace('Z','+00:00').replace(' ','T'))
            rows.append({'norad_ids':[a,b], 'objects':[row['OBJECT_NAME_1'].strip(),row['OBJECT_NAME_2'].strip()],
                         'tca_utc':tca,'reference_miss_distance_km':sep,
                         'reference_relative_speed_km_s':speed,
                         'days_since_epoch':[row['DSE_1'].strip(),row['DSE_2'].strip()]})
        except (ValueError,TypeError,KeyError) as e:
            raise ValueError(f'Invalid row {index}: {e}') from e
    if not rows: raise ValueError('CSV has no encounters')
    return sorted(rows,key=lambda x:x['reference_miss_distance_km'])

def create_report(data, captured_utc, source_url, top=25):
    rows=parse_csv(data)
    return {'schema_version':'orbitguard_socrates_reference_import_v1',
            'status':'reference_imported_not_reproduced',
            'source':'CelesTrak SOCRATES Plus', 'source_url':source_url,
            'capture_utc':captured_utc, 'raw_sha256':sha256(data).hexdigest(),
            'raw_rows':len(rows),'selected_rows':min(top,len(rows)),
            'input_gp_snapshot':'NOT_SUPPLIED',
            'comparison_status':'NOT_VALIDATED',
            'reason':'SOCRATES predictions must be reproduced using GP orbital elements from the same source run; current GP is not a matched historical snapshot.',
            'rows':rows[:top]}

def main(argv=None):
    p=argparse.ArgumentParser(description=__doc__)
    g=p.add_mutually_exclusive_group(required=True)
    g.add_argument('--fetch', action='store_true',help='Download current official SOCRATES CSV')
    g.add_argument('--csv', type=Path,help='Use a previously saved SOCRATES CSV')
    p.add_argument('--output',type=Path,default=Path('data/validation/socrates'))
    p.add_argument('--top',type=int,default=25)
    args=p.parse_args(argv)
    if args.top < 1 or args.top > 1000: p.error('--top must be 1..1000')
    try:
        if args.fetch:
            req=Request(URL,headers={'User-Agent':'OrbitGuard Research Validation/1.0 (non-operational)'})
            with urlopen(req,timeout=45) as f: data=f.read(60_000_001)
            if len(data)>60_000_000: raise ValueError('Unexpected CSV size > 60MB')
            src=URL
        else:
            data=args.csv.read_bytes();src=str(args.csv.resolve())
        captured=datetime.now(timezone.utc).isoformat()
        report=create_report(data,captured,src,args.top)
        args.output.mkdir(parents=True,exist_ok=True)
        marker=datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')+'_'+report['raw_sha256'][:10]
        raw=args.output / f'socrates_{marker}.csv'
        dest=args.output / f'socrates_{marker}_report.json'
        raw.write_bytes(data)
        dest.write_text(json.dumps(report,indent=2),encoding='utf-8')
        print(f'PASS: Imported {report["raw_rows"]} published conjunction predictions')
        print(f'Raw reference: {raw.resolve()}')
        print(f'Validation report: {dest.resolve()}')
        print('IMPORTANT: Not a comparison or validation of OrbitGuard screening yet.')
        print('Top examples:')
        for item in report['rows'][:min(5,len(report['rows']))]:
            print(f'  {item["norad_ids"]} TCA={item["tca_utc"]} range={item["reference_miss_distance_km"]:.6f} km')
        return 0
    except Exception as exc:
        print(f'FAILED: {exc}',file=sys.stderr)
        return 1

if __name__=='__main__': raise SystemExit(main())

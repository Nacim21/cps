from pathlib import Path
import json, html, argparse, statistics, collections

def read_records(path):
    content=path.read_text(encoding='utf-8-sig').strip()
    if not content:return []
    try:
        obj=json.loads(content)
        return obj if isinstance(obj,list) else [obj]
    except json.JSONDecodeError:
        records=[]
        for no,line in enumerate(content.splitlines(),1):
            if line.strip():
                try:records.append(json.loads(line))
                except json.JSONDecodeError as e:raise ValueError(f'{path}:{no}: {e}') from e
        return records

def esc(v):
    if isinstance(v,(dict,list)):v=json.dumps(v,ensure_ascii=False)
    if v is None:v='—'
    return html.escape(str(v),quote=True)

def metric(label,value):return f'<div class="metric"><span>{esc(label)}</span><strong>{esc(value)}</strong></div>'

def table(rows,keys):
    if not rows:return '<p>No records.</p>'
    head=''.join(f'<th>{esc(k)}</th>' for k in keys)
    body=''.join('<tr>'+''.join(f'<td>{esc(r.get(k))}</td>' for k in keys)+'</tr>' for r in rows)
    return f'<div class="scroll"><table><thead><tr>{head}</tr></thead><tbody>{body}</tbody></table></div>'

def stats(rows):
    types=collections.Counter(str(r.get('response_type')) for r in rows if r.get('response_type') is not None)
    statuses=collections.Counter(str(r.get('status')) for r in rows if r.get('status') is not None)
    tags=collections.Counter(str(r.get('tag','unlabeled')) for r in rows)
    vals=[]
    for r in rows:
        for k in ('t_elapsed_ms','elapsed_ms','ms'):
            if isinstance(r.get(k),(int,float)) and not isinstance(r[k],bool):vals.append(r[k]);break
    return tags,types,statuses,vals

def describe(filename,rows):
    name=filename.lower()
    if 'dynamics' in name:return 'Dam-state samples: reservoir level, gate positions, and high-water indicator. Values are raw register readings unless calibrated units are documented.'
    if 'timing' in name:return 'Response-time measurements in milliseconds. This dataset is shown separately from other test types.'
    if 'connrate' in name:return 'Connection-rate trials, including requested rate, measured rate, duration, and recorded outcomes.'
    if 'revert' in name:return 'Recovery or state-reversion events. These logs show observations; they do not independently prove complete recovery or system safety.'
    if 'device' in name or 'plc' in name:return 'Modbus device or PLC response observations. Exception responses are protocol outcomes, not automatically security vulnerabilities.'
    return 'Recorded fuzzer observations.'

def generate(folder,out):
    paths=sorted(p for p in folder.rglob('*') if p.is_file() and p.suffix.lower() in ('.json','.jsonl'))
    if not paths:raise ValueError(f'No JSON or JSONL files in {folder}')
    sections=[]; total=0; warnings=[]
    for p in paths:
        try:rows=read_records(p)
        except (ValueError,UnicodeError) as e:warnings.append(f'{p.name}: {e}');continue
        rows=[r if isinstance(r,dict) else {'value':r} for r in rows]
        total+=len(rows)
        tags,types,statuses,vals=stats(rows)
        keys=list(dict.fromkeys(k for r in rows for k in r.keys()))
        summary=metric('Records',len(rows))
        if types:summary+=metric('Response types',', '.join(f'{k}: {v}' for k,v in types.items()))
        if statuses:summary+=metric('Statuses',', '.join(f'{k}: {v}' for k,v in statuses.items()))
        if vals:summary+=metric('Mean response time',f'{statistics.mean(vals):.3f} ms')+metric('Median response time',f'{statistics.median(vals):.3f} ms')
        tagtext=', '.join(f'{k} ({v})' for k,v in tags.items())
        sections.append(f'<section><h2>{esc(p.relative_to(folder))}</h2><p>{esc(describe(p.name,rows))}</p><p class="tags"><b>Record categories:</b> {esc(tagtext)}</p><div class="metrics">{summary}</div><details><summary>View all {len(rows):,} raw observations</summary>{table(rows,keys)}</details></section>')
    note=''.join(f'<li>{esc(w)}</li>' for w in warnings)
    warning=f'<section><h2>Files that could not be read</h2><ul>{note}</ul></section>' if warnings else ''
    doc='''<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>Dam Fuzzing Experiment Report</title><style>
:root{font-family:system-ui,-apple-system,Segoe UI,sans-serif;color:#182b42;background:#f1f5fa}body{margin:0}header{background:#123657;color:white;padding:36px max(24px,calc((100vw - 1120px)/2))}header h1{margin:0 0 10px;font-size:clamp(24px,4vw,38px)}header p{color:#cde0f1}main{max-width:1120px;margin:28px auto;padding:0 18px}section{background:white;border:1px solid #dce5ed;border-radius:14px;padding:22px;margin:20px 0;box-shadow:0 4px 14px #182b4210}h2{margin-top:0;overflow-wrap:anywhere}.metrics{display:flex;gap:12px;flex-wrap:wrap;margin:16px 0}.metric{background:#edf5fa;border-radius:10px;padding:14px;min-width:145px;flex:1}.metric span{display:block;color:#4e6074;font-size:12px}.metric strong{display:block;margin-top:6px;font-size:18px;overflow-wrap:anywhere}.scroll{overflow:auto;max-height:520px;margin-top:16px}table{border-collapse:collapse;font-size:12px;width:100%}td,th{padding:9px 12px;text-align:left;border-bottom:1px solid #e5ebf1;white-space:nowrap}th{position:sticky;top:0;background:#e6f0f8}tr:nth-child(even){background:#f7f9fc}details{margin-top:18px}summary{cursor:pointer;font-weight:600;color:#12629c}.tags{font-size:13px;color:#536578}footer{text-align:center;color:#6a7887;padding:30px}
</style></head><body><header><h1>Dam Fuzzing Experiment Report</h1><p>Human-readable summary of recorded JSON and JSONL observations</p></header><main><section><h2>Report overview</h2><div class="metrics">'''+metric('Input files',len(sections))+metric('Total records',f'{total:,}')+'''</div><p><strong>Interpretation note:</strong> An exception, timeout, or abnormal response does not by itself establish a security vulnerability. This report summarizes recorded observations, not validated exploitability. Counts from different experiment types should not be combined as though they were identical tests.</p></section>'''+''.join(sections)+warning+'''</main><footer>Generated from supplied experiment files; no invented results.</footer></body></html>'''
    out.parent.mkdir(parents=True,exist_ok=True);out.write_text(doc,encoding='utf-8')
    print(f'Generated {out} from {len(sections)} files and {total} records')

def main():
    parser=argparse.ArgumentParser(description='Create a readable HTML report from fuzzer JSON/JSONL files.')
    parser.add_argument('input',type=Path,help='Input JSON/JSONL file or folder')
    parser.add_argument('-o','--output',type=Path,default=Path('reporting/fuzzer_report.html'))
    args=parser.parse_args()
    if args.input.is_file():
        # report only selected file via a temporary directory without modifying source
        import tempfile,shutil
        with tempfile.TemporaryDirectory() as d:
            shutil.copy2(args.input,Path(d)/args.input.name)
            generate(Path(d),args.output)
    elif args.input.is_dir():generate(args.input,args.output)
    else:parser.error(f'Input not found: {args.input}')
if __name__=='__main__':main()

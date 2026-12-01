import json,sys
calls={}
for l in open(sys.argv[1]):
    e=json.loads(l)
    if e.get('type') not in('assistant','user') or not isinstance(e['message']['content'],list): continue
    for b in e['message']['content']:
        if b.get('type')=='tool_use': calls[b['id']]=(b['name'],b['input'].get('file_path') or json.dumps(b['input']))
        if b.get('type')=='tool_result':
            r=b.get('content'); r=r if isinstance(r,str) else ' '.join(x.get('text','') for x in r)
            n,p=calls[b['tool_use_id']]
            print(n,p.replace('/home/razorblade23','~')[-70:], '->', ('DENIED: '+r[:200].replace('\n',' ')) if b.get('is_error') else 'ALLOWED (%d chars)'%len(r))

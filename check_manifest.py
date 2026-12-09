import json
with open('test_output.png.manifest.json') as f:
    data = json.load(f)
print('Detections:')
for d in data['detections']:
    print(f'  {d["entity"]}: source={d["source"]} conf={d["confidence"]:.2f} text={d.get("text")}')
print()
print('Verification:', data['verification']['status'])
print('Leaks:', len(data['verification'].get('leaks', [])))

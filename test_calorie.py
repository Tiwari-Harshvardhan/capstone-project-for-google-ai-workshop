import requests
from fooddataCentralapi import food_api as KEY
import json

food_name = 'banana'
body = {"query": food_name, "pageSize": 1, "api_key": KEY}
try:
    r = requests.post('https://api.nal.usda.gov/fdc/v1/foods/search', json=body, timeout=10)
    r.raise_for_status()
    data = r.json()
    print(json.dumps(data, indent=2)[:1000])
    calories = None
    foods = data.get('foods') or []
    if foods:
        first = foods[0]
        for nut in first.get('foodNutrients', []) if isinstance(first.get('foodNutrients', []), list) else []:
            name = (nut.get('nutrientName') or '').lower()
            unit = (nut.get('unitName') or '').lower()
            val = nut.get('value')
            if val is None:
                continue
            if 'energy' in name or 'kcal' in unit or 'calorie' in name:
                try:
                    calories = float(val)
                    break
                except Exception:
                    continue
    print('calories:', calories)
    if calories:
        print('percent:', (calories / 2000) * 100)
except Exception as e:
    print('error', e)

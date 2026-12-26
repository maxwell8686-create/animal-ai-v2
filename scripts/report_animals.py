from animal_ai.config import load_config
import sqlite3

cfg = load_config('configs/development.yaml')
db_path = cfg.paths.database
conn = sqlite3.connect(str(db_path))
conn.row_factory = sqlite3.Row
cur = conn.cursor()

print('DB:', db_path)
print('Totals:')
print('  videos:', cur.execute('SELECT COUNT(*) FROM videos').fetchone()[0])
print('  detections:', cur.execute('SELECT COUNT(*) FROM detections').fetchone()[0])
print('  detections with animal_id:', cur.execute('SELECT COUNT(*) FROM detections WHERE animal_id IS NOT NULL').fetchone()[0])
print('  unassigned detections:', cur.execute('SELECT COUNT(*) FROM detections WHERE animal_id IS NULL').fetchone()[0])
print('  animals:', cur.execute('SELECT COUNT(*) FROM animals').fetchone()[0])

print('\nTop animals by detection count:')
for row in cur.execute('''
    SELECT a.id, a.name, s.common_name, COUNT(d.id) AS cnt
    FROM animals a
    LEFT JOIN species s ON a.species_id = s.id
    LEFT JOIN detections d ON d.animal_id = a.id
    GROUP BY a.id
    ORDER BY cnt DESC
    LIMIT 10
'''):
    print(f"  id={row['id']} name={row['name']} species={row['common_name']} count={row['cnt']}")

print('\nTop species by animals:')
for row in cur.execute('''
    SELECT s.common_name, COUNT(a.id) as cnt
    FROM species s
    LEFT JOIN animals a ON a.species_id = s.id
    GROUP BY s.id
    ORDER BY cnt DESC
    LIMIT 10
'''):
    print(f"  species={row[0]} animals={row[1]}")

conn.close()


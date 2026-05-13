"""
setup_elasticsearch.py
Запустите один раз для создания индекса и загрузки CSV в Elasticsearch.

Usage:
    python setup_elasticsearch.py
    python setup_elasticsearch.py --csv path/to/vanzari_data.csv
    python setup_elasticsearch.py --host http://localhost:9200
"""
import argparse
import pandas as pd
from elasticsearch import Elasticsearch, helpers
from datetime import datetime
import os

INDEX_NAME = 'vanzari'

MAPPING = {
    "mappings": {
        "properties": {
            "id_comanda":      {"type": "integer"},
            "data":            {"type": "date", "format": "yyyy-MM-dd"},
            "produs":          {"type": "keyword"},
            "categorie":       {"type": "keyword"},
            "pret":            {"type": "float"},
            "cantitate":       {"type": "integer"},
            "oras":            {"type": "keyword"},
            "valoare_totala":  {"type": "float"}
        }
    }
}

def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--csv',  default='vanzari_data.csv')
    parser.add_argument('--host', default='http://localhost:9200')
    args = parser.parse_args()

    es = Elasticsearch([args.host])
    if not es.ping():
        print(f"❌  Нет соединения с Elasticsearch на {args.host}")
        return

    # (Re)create index
    if es.indices.exists(index=INDEX_NAME):
        es.indices.delete(index=INDEX_NAME)
        print(f"🗑   Удалён существующий индекс '{INDEX_NAME}'")
    es.indices.create(index=INDEX_NAME, body=MAPPING)
    print(f"✅  Создан индекс '{INDEX_NAME}'")

    # Load CSV
    csv_path = args.csv
    if not os.path.exists(csv_path):
        # try sibling directory
        csv_path = os.path.join(os.path.dirname(__file__), args.csv)
    df = pd.read_csv(csv_path)
    print(f"📂  Загружено {len(df)} строк из {csv_path}")

    # Bulk index
    def gen_actions():
        for _, row in df.iterrows():
            yield {
                "_index": INDEX_NAME,
                "_id":    int(row['id_comanda']),
                "_source": {
                    "id_comanda":     int(row['id_comanda']),
                    "data":           row['data'],
                    "produs":         row['produs'],
                    "categorie":      row['categorie'],
                    "pret":           float(row['pret']),
                    "cantitate":      int(row['cantitate']),
                    "oras":           row['oras'],
                    "valoare_totala": float(row['valoare_totala'])
                }
            }

    success, failed = helpers.bulk(es, gen_actions(), raise_on_error=False)
    print(f"✅  Проиндексировано {success} документов  |  Ошибок: {failed}")

if __name__ == '__main__':
    main()

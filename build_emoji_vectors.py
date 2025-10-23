# build_emoji_vectors.py
from sentence_transformers import SentenceTransformer
import emoji
import numpy as np
import pickle

print("Ładowanie modelu wektoryzacji...")
# Używamy modelu wielojęzycznego, który dobrze rozumie polski i angielski
model = SentenceTransformer('sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2') 
print("Model załadowany.")

emoji_list = list(emoji.EMOJI_DATA.keys())
# Bierzemy angielskie opisy emoji, ponieważ są bardziej kompletne
descriptions = [emoji.demojize(e).replace(":", "").replace("_", " ") for e in emoji_list]

print(f"Kodowanie {len(descriptions)} opisów emoji na wektory...")
embeddings = model.encode(descriptions, show_progress_bar=True)
print("Kodowanie zakończone.")

# Zapisujemy wektory i odpowiadające im emoji do pliku
vector_database = {
    'emojis': emoji_list,
    'vectors': embeddings
}

with open('emoji_vectors.pkl', 'wb') as f:
    pickle.dump(vector_database, f)

print("Baza wektorów emoji została zapisana w 'emoji_vectors.pkl'")
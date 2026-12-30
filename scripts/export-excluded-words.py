"""Export the existing Laya exclusions for embedding in the standalone Go bot."""
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'experiments/laya'))
from production_policy import EXCLUDED_WORDS

if __name__ == '__main__':
    target = ROOT / 'cmd/discord-bot/excluded_words.txt'
    target.write_text(''.join(word + '\n' for word in EXCLUDED_WORDS), encoding='utf-8')

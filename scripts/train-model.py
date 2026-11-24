"""Train a local YOLO dataset using supplied local weights."""
import argparse
from pathlib import Path

parser = argparse.ArgumentParser()
parser.add_argument('--data', type=Path, required=True)
parser.add_argument('--weights', type=Path, required=True)
parser.add_argument('--epochs', type=int, default=100)
parser.add_argument('--device', default='cpu')
parser.add_argument('--output', type=Path, default=Path('data/training'))
args = parser.parse_args()
if not args.data.is_file() or not args.weights.is_file():
    raise SystemExit('请提供本地数据集配置与初始权重，不会自动下载数据或模型。')
from ultralytics import YOLO
model = YOLO(str(args.weights.resolve()))
model.train(data=str(args.data.resolve()), epochs=args.epochs, device=args.device, project=str(args.output.resolve()), name='urban-model', exist_ok=False)

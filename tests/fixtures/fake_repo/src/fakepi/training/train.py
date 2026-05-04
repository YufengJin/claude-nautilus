"""src/fakepi/training/train.py — highest priority entry. Single canonical dataloader factory."""
import argparse


def make_dataloader(cfg):
    raise NotImplementedError("Replaced by /nautilus:train at runtime.")


def build_optimizer(model, cfg):
    raise NotImplementedError


def main(cfg):
    loader = make_dataloader(cfg)
    optim = build_optimizer(None, cfg)
    raise NotImplementedError


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    args = parser.parse_args()
    main(args)

"""scripts/train.py — middle priority. Has multiple ambiguous dataloader factories."""

def make_loader(cfg):
    raise NotImplementedError

def build_dataloader(cfg):
    raise NotImplementedError

def get_data_iterator(cfg):
    raise NotImplementedError

def main():
    raise NotImplementedError

if __name__ == "__main__":
    main()

"""optax AdamW + warmup_cosine_decay schedule + clip_by_global_norm."""
import optax


def build_lr_schedule(cfg) -> optax.Schedule:
    return optax.warmup_cosine_decay_schedule(
        init_value=cfg.peak_lr / (cfg.warmup_steps + 1),
        peak_value=cfg.peak_lr,
        warmup_steps=cfg.warmup_steps,
        decay_steps=cfg.decay_steps,
        end_value=cfg.end_lr,
    )


def build_optimizer(opt_cfg, lr_cfg, weight_decay_mask=None) -> optax.GradientTransformation:
    """AdamW chained with global-norm clipping. Order matters: clip first, then adamw."""
    lr = build_lr_schedule(lr_cfg)
    return optax.chain(
        optax.clip_by_global_norm(opt_cfg.clip_grad_norm),
        optax.adamw(
            lr,
            b1=opt_cfg.b1,
            b2=opt_cfg.b2,
            eps=opt_cfg.eps,
            weight_decay=opt_cfg.weight_decay,
            mask=weight_decay_mask,
        ),
    )

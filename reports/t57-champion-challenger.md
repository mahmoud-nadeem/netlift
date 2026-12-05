# T57 champion–challenger table (validation, Criteo conversion)

Within-arm bootstrap, 1000 resamples, seed 42, 95% percentile intervals; scikit-uplift; uplift@k strategy `overall`, ties at the cut: fractional (ADR 0007). Produced by `scripts/champion_challenger_table.py`. Preliminary: validation only; the champion is confirmed at T70.

Code (commit that computed each column):

- qini: `72bfba5400185a06a06221f6036f8cdafaa67f4e`
- auuc: `72bfba5400185a06a06221f6036f8cdafaa67f4e`
- uplift_at_10: `72bfba5400185a06a06221f6036f8cdafaa67f4e`
- uplift_at_20: `72bfba5400185a06a06221f6036f8cdafaa67f4e`
- uplift_at_30: `72bfba5400185a06a06221f6036f8cdafaa67f4e`

Inputs (SHA-256):

- outcomes: `acc1fb171ad5d180845a63bedb187be17e74b6e0f5a40a154705e5ee4ff043c0`
- uplift_forest: `bc1f85a3ae1f7c5fe615e5e81a3881bfe99c60b9cd5b6feb78acbf86d29f1eef`
- t_learner: `cd71ea42fde9dd193f694e889895415840384c54c153bcacc91dbe03e0f4d24a`
- x_learner: `688d93366cdfdf525710fa58a758f9115c9d80403bed88638e4440eacebb4d52`
- response_model: `2b41f120a4e7c6dbd899a4e9e87241ff276c0bdf188460fd639e078710ae3363`

## Metrics

| Model | qini | auuc | uplift_at_10 | uplift_at_20 | uplift_at_30 |
|---|---|---|---|---|---|
| uplift_forest | 0.158352 [0.127605, 0.189846] | 0.005110 [0.004186, 0.006051] | 0.007238 [0.005762, 0.008712] | 0.004372 [0.003647, 0.005095] | 0.003135 [0.002665, 0.003607] |
| t_learner | 0.174857 [0.144557, 0.205446] | 0.005667 [0.004759, 0.006560] | 0.007829 [0.006375, 0.009244] | 0.004802 [0.004093, 0.005497] | 0.003389 [0.002942, 0.003863] |
| x_learner | 0.193254 [0.162823, 0.223754] | 0.006249 [0.005323, 0.007133] | 0.008374 [0.006939, 0.009751] | 0.004991 [0.004285, 0.005679] | 0.003538 [0.003091, 0.003998] |
| response_model | 0.182912 [0.154422, 0.214914] | 0.005924 [0.005083, 0.006815] | 0.007986 [0.006496, 0.009450] | 0.004886 [0.004181, 0.005609] | 0.003482 [0.003035, 0.003957] |

## Paired difference against the forest (challenger − forest)

| Model | qini | auuc | uplift_at_10 | uplift_at_20 | uplift_at_30 |
|---|---|---|---|---|---|
| t_learner | 0.016505 [0.003624, 0.029453] | 0.000557 [0.000138, 0.000984] | 0.000590 [0.000099, 0.001077] | 0.000430 [0.000175, 0.000666] | 0.000254 [0.000099, 0.000407] |
| x_learner | 0.034903 [0.018372, 0.051682] | 0.001139 [0.000593, 0.001674] | 0.001136 [0.000576, 0.001697] | 0.000619 [0.000372, 0.000869] | 0.000403 [0.000224, 0.000575] |
| response_model | 0.024560 [0.015100, 0.033501] | 0.000814 [0.000506, 0.001103] | 0.000748 [0.000271, 0.001183] | 0.000513 [0.000281, 0.000699] | 0.000347 [0.000202, 0.000490] |

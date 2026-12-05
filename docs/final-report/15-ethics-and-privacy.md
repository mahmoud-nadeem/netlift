# 15. Ethics and privacy

Owner: Aliaa Gomaa. Drafted by Mahmoud, reviewed by the owner.

- **No personal data.** Both datasets are public and de-identified. NetLift collects, processes
  and publishes no personal data (specification §53; NFR-05 in
  `docs/requirements/04-non-functional-requirements.md`). Neither dataset has a customer
  identifier, and no attempt is made to re-identify anyone.
- **No data leaves in the artefacts.** The exported champion holds no data rows: MLflow's saved
  input example is removed, and the manifest records `contains_data_rows: false` (#131). The
  website's synthetic demo rows are random numbers, labelled as such. The repository and the DEPI
  upload contain no data files (`.gitignore`; the history scan before each DEPI upload). One
  notebook, `notebooks/01_hillstrom_exploration.ipynb`, stored five rows of the public Hillstrom
  dataset in a cell output; #148 clears it (open, awaiting review at 20:15 on 5 Dec).
- **Effects belong to groups, not labels on individuals.** An uplift score places a customer in a
  decile. The recommendation comes from that decile's measured effect and interval on held-out
  data. It is not a statement about the individual. When the evidence is too weak, the system
  abstains and says why. It does not hide the abstention (§53).
- **Acceptable use.** Uplift modelling is behaviour modification with a measured effect size. Its
  acceptable use is choosing whom to offer a benefit or a contact, with the effect measured and
  stated. It is not acceptable for withholding something a customer is entitled to.
- **Proxies.** Differential treatment by segment can become discriminatory through proxies. On
  Hillstrom the features are purchase history and channel. On Criteo they are anonymised, so a
  targeting-rate audit across demographic-adjacent segments can only be described structurally
  (§53).
- **The holdout.** In the replay, the holdout is the control arm of a past experiment. This project
  withholds nothing from anyone (§53).
- **Licence.** The Criteo-derived model is shared under CC BY-NC-SA 4.0, for non-commercial use
  only, with the dataset's citation.

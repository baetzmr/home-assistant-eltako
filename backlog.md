
* raise warning if base id of gateway differs for those where base id can be detected.
* covers: allow decimal values for `time_closes` / `time_opens` (e.g. 17.4 s);
  the runtime is already sent in 0.1 s units, only the schema (`vol.Coerce(int)`)
  limits the configuration to whole seconds. Integers must keep working.

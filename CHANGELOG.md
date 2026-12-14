# Changelog

## 1.2.2

- Enable remote locking in the M531 profile and support its advertisement
  state aliases. Pass `use_advertisement_state_aliases` from the model profile
  to `parse_advertisement_data` to opt in. The diagnostic labels for these
  states are `locked_alias_4` and `unlocked_alias_5`. Existing parser calls
  are unchanged. Keep saved command permissions when updating existing locks.
- Require a matching version tag and nonempty release notes before publishing
  packages to PyPI or creating a GitHub release. The GitHub release uses the
  notes validated during the build.
- Give the package build a read-only repository token and reserve repository
  write access for the GitHub release job.

## 1.2.1

- Give BLE connection setup and command I/O separate timeouts. When a connection
  completes after cancellation or timeout, attempt to disconnect it. New
  connection attempts fail while cleanup is in progress.
- Reject malformed cloud responses, bootstrap data and non-finite battery
  profile values while preserving support for valid empty device lists.
- Add Python 3.14 to the supported and tested Python versions.
- Omit sensitive credentials and bootstrap fields from object representations.

## 1.2.0

- Added provisional `M521` model support and a generic fallback profile for
  newly observed Airbnk lock models

## 1.1.0

- Added a live-validated `M532` model profile with remote-lock support
- Restored CI type checking for the mutable BLE operation checksum buffer
- Updated release automation to publish the matching `CHANGELOG.md` section as
  the GitHub release body
- Added release guidance and version consistency checks for future release prep

## 1.0.1

- Published the first PyPI-backed release using GitHub Actions Trusted
  Publishing
- Added explicit public README disclaimers that the project is unofficial and
  unaffiliated with Airbnk and WeHere

## 1.0.0

- Initial standalone release of the extracted Airbnk / WeHere communication
  library
- Added async cloud onboarding client with session injection and IPv4 fallback
  support
- Added BLE command client for active lock operations and connectivity probes
- Added protocol helpers for bootstrap decryption, advert parsing, status
  parsing, and battery profile handling

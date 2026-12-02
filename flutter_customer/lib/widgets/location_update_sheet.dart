import 'dart:async';

import 'package:flutter/material.dart';
import 'package:provider/provider.dart';

import '../core/app_theme.dart';
import '../providers/app_state.dart';
import '../services/location_service.dart';
import 'app_error_notice.dart';

enum _LocationStage {
  checkingGps,
  gpsDisabled,
  waitingForGpsReturn,
  checkingPermission,
  permissionDenied,
  permissionPermanentlyDenied,
  fetchingPosition,
  saving,
  error,
}

Future<String?> showLocationUpdateSheet(
  BuildContext context, {
  bool saveToProfile = true,
}) {
  return showModalBottomSheet<String>(
    context: context,
    isScrollControlled: true,
    useSafeArea: true,
    shape: const RoundedRectangleBorder(
      borderRadius: BorderRadius.vertical(top: Radius.circular(24)),
    ),
    builder: (_) => _LocationUpdateSheet(saveToProfile: saveToProfile),
  );
}

class _LocationUpdateSheet extends StatefulWidget {
  final bool saveToProfile;

  const _LocationUpdateSheet({required this.saveToProfile});

  @override
  State<_LocationUpdateSheet> createState() => _LocationUpdateSheetState();
}

class _LocationUpdateSheetState extends State<_LocationUpdateSheet>
    with WidgetsBindingObserver {
  _LocationStage _stage = _LocationStage.checkingGps;
  Object? _error;
  bool _awaitingGpsSettings = false;
  bool _awaitingPermissionSettings = false;
  String? _gpsStillOffHint;
  LocationCoordinates? _capturedCoords;

  @override
  void initState() {
    super.initState();
    WidgetsBinding.instance.addObserver(this);
    unawaited(_runFlow());
  }

  @override
  void dispose() {
    WidgetsBinding.instance.removeObserver(this);
    super.dispose();
  }

  @override
  void didChangeAppLifecycleState(AppLifecycleState state) {
    if (state != AppLifecycleState.resumed || !mounted) return;
    if (_awaitingGpsSettings) {
      _awaitingGpsSettings = false;
      unawaited(_resumeAfterGpsSettings());
    } else if (_awaitingPermissionSettings) {
      _awaitingPermissionSettings = false;
      unawaited(_resumeAfterPermissionSettings());
    }
  }

  Future<void> _resumeAfterGpsSettings() async {
    if (!mounted) return;
    setState(() {
      _stage = _LocationStage.checkingGps;
      _error = null;
    });
    await Future<void>.delayed(const Duration(milliseconds: 250));
    if (!mounted) return;
    await _runFlow(fromSettingsReturn: true);
  }

  Future<void> _resumeAfterPermissionSettings() async {
    if (!mounted) return;
    setState(() {
      _stage = _LocationStage.checkingPermission;
      _error = null;
    });
    await Future<void>.delayed(const Duration(milliseconds: 200));
    if (!mounted) return;
    await _runPermissionAndFetch();
  }

  Future<void> _runFlow({bool fromSettingsReturn = false}) async {
    final state = context.read<AppState>();
    if (!mounted) return;
    setState(() {
      _stage = _LocationStage.checkingGps;
      _error = null;
      if (!fromSettingsReturn) _gpsStillOffHint = null;
    });

    try {
      final gpsOn = await state.locationService.isGpsEnabled();
      if (!mounted) return;
      if (!gpsOn) {
        setState(() {
          _stage = _LocationStage.gpsDisabled;
          if (fromSettingsReturn) {
            _gpsStillOffHint =
                'GPS is still turned off. Enable Location in device settings and return to continue.';
          }
        });
        return;
      }
      _gpsStillOffHint = null;
      await _runPermissionAndFetch();
    } catch (e) {
      if (!mounted) return;
      setState(() {
        _stage = _LocationStage.error;
        _error = e;
      });
    }
  }

  Future<void> _runPermissionAndFetch() async {
    final state = context.read<AppState>();
    if (!mounted) return;
    setState(() {
      _stage = _LocationStage.checkingPermission;
      _error = null;
    });

    try {
      var perm = await state.locationService.checkPermission();
      if (perm != LocationPermissionState.granted) {
        perm = await state.locationService.requestPermission();
      }
      if (!mounted) return;
      if (perm == LocationPermissionState.denied) {
        setState(() => _stage = _LocationStage.permissionDenied);
        return;
      }
      if (perm == LocationPermissionState.permanentlyDenied) {
        setState(() => _stage = _LocationStage.permissionPermanentlyDenied);
        return;
      }

      setState(() => _stage = _LocationStage.fetchingPosition);
      final coords = await state.locationService.getCurrentPosition();
      if (!mounted) return;
      _capturedCoords = coords;
      await _saveCapturedLocation(coords);
    } catch (e) {
      if (!mounted) return;
      setState(() {
        _stage = _LocationStage.error;
        _error = e;
      });
    }
  }

  Future<void> _saveCapturedLocation(LocationCoordinates coords) async {
    if (!widget.saveToProfile) {
      Navigator.of(context).pop(coords.formatted);
      return;
    }
    setState(() {
      _stage = _LocationStage.saving;
      _error = null;
    });
    try {
      final saved = await context.read<AppState>().updateLocation(coords.formatted);
      if (mounted) {
        Navigator.of(context).pop(saved);
      }
    } catch (e) {
      if (!mounted) return;
      setState(() {
        _stage = _LocationStage.error;
        _error = e;
      });
    }
  }

  Future<void> _redirectToGpsSettings() async {
    final state = context.read<AppState>();
    setState(() {
      _awaitingGpsSettings = true;
      _stage = _LocationStage.waitingForGpsReturn;
      _gpsStillOffHint = null;
    });
    await state.locationService.openLocationSettings();
  }

  Future<void> _redirectToAppSettings() async {
    final state = context.read<AppState>();
    setState(() => _awaitingPermissionSettings = true);
    await state.locationService.openAppSettings();
  }

  @override
  Widget build(BuildContext context) {
    return Padding(
      padding: const EdgeInsets.fromLTRB(20, 14, 20, 24),
      child: Column(
        mainAxisSize: MainAxisSize.min,
        crossAxisAlignment: CrossAxisAlignment.stretch,
        children: [
          Center(
            child: Container(
              width: 40,
              height: 4,
              decoration: BoxDecoration(
                color: const Color(0xFFD6E2EC),
                borderRadius: BorderRadius.circular(999),
              ),
            ),
          ),
          const SizedBox(height: 16),
          Row(
            children: [
              Container(
                padding: const EdgeInsets.all(10),
                decoration: BoxDecoration(
                  color: AppTheme.oceanSoft,
                  borderRadius: BorderRadius.circular(14),
                ),
                child: const Icon(
                  Icons.my_location_rounded,
                  color: AppTheme.oceanPrimary,
                  size: 22,
                ),
              ),
              const SizedBox(width: 12),
              const Expanded(
                child: Column(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: [
                    Text(
                      'Update GPS Location',
                      style: TextStyle(
                        fontSize: 17.5,
                        fontWeight: FontWeight.w800,
                        color: AppTheme.ink,
                      ),
                    ),
                    Text(
                      'Used by technicians to reach your purifier location',
                      style: TextStyle(fontSize: 12, color: AppTheme.muted),
                    ),
                  ],
                ),
              ),
            ],
          ),
          const SizedBox(height: 18),
          _buildStageBody(),
        ],
      ),
    );
  }

  Widget _buildStageBody() {
    switch (_stage) {
      case _LocationStage.checkingGps:
        return _loadingCard('Checking GPS status...');
      case _LocationStage.checkingPermission:
        return _loadingCard('Checking location permission...');
      case _LocationStage.fetchingPosition:
        return _loadingCard('Detecting your current GPS location...');
      case _LocationStage.saving:
        return _loadingCard('Saving location to your profile...');
      case _LocationStage.waitingForGpsReturn:
        return Column(
          crossAxisAlignment: CrossAxisAlignment.stretch,
          children: [
            Container(
              padding: const EdgeInsets.all(14),
              decoration: BoxDecoration(
                color: AppTheme.oceanSoft.withValues(alpha: 0.7),
                borderRadius: BorderRadius.circular(14),
                border: Border.all(color: AppTheme.oceanPrimary.withValues(alpha: 0.25)),
              ),
              child: const Row(
                children: [
                  SizedBox(
                    width: 20,
                    height: 20,
                    child: CircularProgressIndicator(
                      strokeWidth: 2.2,
                      color: AppTheme.oceanPrimary,
                    ),
                  ),
                  SizedBox(width: 12),
                  Expanded(
                    child: Text(
                      'Turn on GPS in Settings, then press Back to return here. Your location will update automatically.',
                      style: TextStyle(
                        fontSize: 13,
                        fontWeight: FontWeight.w600,
                        color: AppTheme.ink,
                      ),
                    ),
                  ),
                ],
              ),
            ),
            const SizedBox(height: 14),
            Row(
              children: [
                Expanded(
                  child: OutlinedButton(
                    onPressed: () => Navigator.of(context).pop(),
                    child: const Text('Cancel'),
                  ),
                ),
                const SizedBox(width: 10),
                Expanded(
                  child: ElevatedButton(
                    onPressed: () {
                      _awaitingGpsSettings = false;
                      _runFlow(fromSettingsReturn: true);
                    },
                    child: const Text('I Turned It On'),
                  ),
                ),
              ],
            ),
          ],
        );
      case _LocationStage.gpsDisabled:
        return Column(
          crossAxisAlignment: CrossAxisAlignment.stretch,
          children: [
            Container(
              padding: const EdgeInsets.all(14),
              decoration: BoxDecoration(
                color: AppTheme.warning.withValues(alpha: 0.1),
                borderRadius: BorderRadius.circular(14),
                border: Border.all(color: AppTheme.warning.withValues(alpha: 0.3)),
              ),
              child: Row(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  const Icon(Icons.location_off_rounded, color: AppTheme.warning, size: 22),
                  const SizedBox(width: 10),
                  Expanded(
                    child: Column(
                      crossAxisAlignment: CrossAxisAlignment.start,
                      children: [
                        const Text(
                          'GPS is Turned Off',
                          style: TextStyle(
                            color: AppTheme.warning,
                            fontWeight: FontWeight.w800,
                            fontSize: 14,
                          ),
                        ),
                        const SizedBox(height: 4),
                        Text(
                          _gpsStillOffHint ??
                              'Please turn on Location / GPS in device settings, then come back here to update automatically.',
                          style: const TextStyle(
                            color: AppTheme.ink,
                            fontSize: 12.8,
                            height: 1.35,
                          ),
                        ),
                      ],
                    ),
                  ),
                ],
              ),
            ),
            const SizedBox(height: 14),
            Row(
              children: [
                Expanded(
                  child: OutlinedButton(
                    onPressed: () => Navigator.of(context).pop(),
                    child: const Text('Cancel'),
                  ),
                ),
                const SizedBox(width: 10),
                Expanded(
                  child: ElevatedButton.icon(
                    onPressed: _redirectToGpsSettings,
                    icon: const Icon(Icons.settings_rounded, size: 18),
                    label: const Text('Turn On GPS'),
                  ),
                ),
              ],
            ),
          ],
        );
      case _LocationStage.permissionDenied:
        return Column(
          crossAxisAlignment: CrossAxisAlignment.stretch,
          children: [
            const AppErrorNotice(
              error: 'Location permission is required to read your current coordinates.',
            ),
            const SizedBox(height: 14),
            Row(
              children: [
                Expanded(
                  child: OutlinedButton(
                    onPressed: () => Navigator.of(context).pop(),
                    child: const Text('Cancel'),
                  ),
                ),
                const SizedBox(width: 10),
                Expanded(
                  child: ElevatedButton(
                    onPressed: _runPermissionAndFetch,
                    child: const Text('Allow Permission'),
                  ),
                ),
              ],
            ),
          ],
        );
      case _LocationStage.permissionPermanentlyDenied:
        return Column(
          crossAxisAlignment: CrossAxisAlignment.stretch,
          children: [
            const AppErrorNotice(
              error: 'Location permission was blocked. Enable Location permission in App Settings, then return here.',
            ),
            const SizedBox(height: 14),
            Row(
              children: [
                Expanded(
                  child: OutlinedButton(
                    onPressed: () => Navigator.of(context).pop(),
                    child: const Text('Cancel'),
                  ),
                ),
                const SizedBox(width: 10),
                Expanded(
                  child: ElevatedButton(
                    onPressed: _redirectToAppSettings,
                    child: const Text('App Settings'),
                  ),
                ),
              ],
            ),
          ],
        );
      case _LocationStage.error:
        return Column(
          crossAxisAlignment: CrossAxisAlignment.stretch,
          children: [
            AppErrorNotice(error: _error ?? 'Could not update location.'),
            const SizedBox(height: 14),
            Row(
              children: [
                Expanded(
                  child: OutlinedButton(
                    onPressed: () => Navigator.of(context).pop(),
                    child: const Text('Close'),
                  ),
                ),
                const SizedBox(width: 10),
                Expanded(
                  child: ElevatedButton(
                    onPressed: () {
                      final captured = _capturedCoords;
                      if (captured != null) {
                        _saveCapturedLocation(captured);
                      } else {
                        _runFlow();
                      }
                    },
                    child: Text(_capturedCoords != null ? 'Retry Save' : 'Try Again'),
                  ),
                ),
              ],
            ),
          ],
        );
    }
  }

  Widget _loadingCard(String text) {
    return Container(
      padding: const EdgeInsets.symmetric(horizontal: 14, vertical: 18),
      decoration: BoxDecoration(
        color: AppTheme.bgLight,
        borderRadius: BorderRadius.circular(14),
        border: Border.all(color: AppTheme.border),
      ),
      child: Row(
        children: [
          const SizedBox(
            width: 22,
            height: 22,
            child: CircularProgressIndicator(
              strokeWidth: 2.5,
              color: AppTheme.oceanPrimary,
            ),
          ),
          const SizedBox(width: 14),
          Expanded(
            child: Text(
              text,
              style: const TextStyle(
                color: AppTheme.ink,
                fontWeight: FontWeight.w700,
                fontSize: 13.5,
              ),
            ),
          ),
        ],
      ),
    );
  }
}

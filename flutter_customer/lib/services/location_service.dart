import 'dart:async';

import 'package:flutter/services.dart';

import '../core/app_error.dart';

enum LocationPermissionState {
  granted,
  denied,
  permanentlyDenied,
}

class LocationCoordinates {
  final double latitude;
  final double longitude;

  const LocationCoordinates({
    required this.latitude,
    required this.longitude,
  });

  String get formatted =>
      '${latitude.toStringAsFixed(6)}, ${longitude.toStringAsFixed(6)}';
}

class LocationService {
  static const MethodChannel _channel = MethodChannel('pureh2o/location');

  LocationPermissionState _parsePermission(String? raw) {
    switch (raw) {
      case 'granted':
        return LocationPermissionState.granted;
      case 'permanently_denied':
        return LocationPermissionState.permanentlyDenied;
      default:
        return LocationPermissionState.denied;
    }
  }

  Future<bool> isGpsEnabled() async {
    final enabled = await _channel.invokeMethod<bool>('isGpsEnabled');
    return enabled == true;
  }

  Future<void> openLocationSettings() async {
    await _channel.invokeMethod<bool>('openLocationSettings');
  }

  Future<LocationPermissionState> checkPermission() async {
    final raw = await _channel.invokeMethod<String>('checkPermission');
    return _parsePermission(raw);
  }

  Future<LocationPermissionState> requestPermission() async {
    final raw = await _channel.invokeMethod<String>('requestPermission');
    return _parsePermission(raw);
  }

  Future<void> openAppSettings() async {
    await _channel.invokeMethod<bool>('openAppSettings');
  }

  Future<LocationCoordinates> getCurrentPosition() async {
    try {
      final raw = await _channel
          .invokeMapMethod<String, dynamic>('getCurrentPosition')
          .timeout(const Duration(seconds: 20));
      final lat = (raw?['latitude'] as num?)?.toDouble();
      final lng = (raw?['longitude'] as num?)?.toDouble();
      if (lat == null || lng == null) {
        throw const LocationServiceException(
          LocationIssueType.unavailable,
          'Could not read your GPS coordinates. Please try again.',
        );
      }
      return LocationCoordinates(latitude: lat, longitude: lng);
    } on LocationServiceException {
      rethrow;
    } on TimeoutException {
      throw const LocationServiceException(
        LocationIssueType.timeout,
        'GPS signal took too long. Try moving near a window or outdoors and retry.',
      );
    } on PlatformException catch (e) {
      switch (e.code) {
        case 'GPS_DISABLED':
          throw const LocationServiceException(
            LocationIssueType.gpsDisabled,
            'GPS is turned off. Please turn on Location in Settings.',
          );
        case 'PERMISSION_DENIED':
          throw const LocationServiceException(
            LocationIssueType.permissionDenied,
            'Location permission is required to update your location.',
          );
        case 'LOCATION_TIMEOUT':
          throw const LocationServiceException(
            LocationIssueType.timeout,
            'Could not detect GPS location in time. Try again in an open area.',
          );
        default:
          throw LocationServiceException(
            LocationIssueType.unavailable,
            (e.message ?? '').trim().isNotEmpty
                ? e.message!.trim()
                : 'Unable to detect your GPS location right now.',
          );
      }
    }
  }
}

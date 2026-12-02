import 'dart:async';
import 'dart:io';

import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:http/http.dart' as http;

import 'app_theme.dart';

enum AppErrorKind {
  internet,
  location,
  server,
  validation,
  unknown,
}

enum LocationIssueType {
  gpsDisabled,
  permissionDenied,
  permissionPermanentlyDenied,
  timeout,
  unavailable,
}

class ApiException implements Exception {
  final String message;
  final int? statusCode;
  final AppErrorKind kind;

  ApiException(
    this.message, {
    this.statusCode,
    AppErrorKind? kind,
  }) : kind = kind ?? _inferKindFromStatus(statusCode);

  static AppErrorKind _inferKindFromStatus(int? statusCode) {
    if (statusCode == null) return AppErrorKind.unknown;
    if (statusCode >= 500) return AppErrorKind.server;
    if (statusCode >= 400) return AppErrorKind.validation;
    return AppErrorKind.unknown;
  }

  @override
  String toString() => message;
}

class LocationServiceException implements Exception {
  final LocationIssueType issue;
  final String message;

  const LocationServiceException(this.issue, this.message);

  @override
  String toString() => message;
}

class AppErrorInfo {
  final AppErrorKind kind;
  final String title;
  final String message;

  const AppErrorInfo({
    required this.kind,
    required this.title,
    required this.message,
  });

  bool get isInternetError => kind == AppErrorKind.internet;

  IconData get icon {
    switch (kind) {
      case AppErrorKind.internet:
        return Icons.wifi_off_rounded;
      case AppErrorKind.location:
        return Icons.location_off_rounded;
      case AppErrorKind.server:
        return Icons.cloud_off_rounded;
      case AppErrorKind.validation:
      case AppErrorKind.unknown:
        return Icons.error_outline_rounded;
    }
  }

  Color get color {
    switch (kind) {
      case AppErrorKind.internet:
      case AppErrorKind.location:
        return AppTheme.warning;
      case AppErrorKind.server:
      case AppErrorKind.validation:
      case AppErrorKind.unknown:
        return AppTheme.danger;
    }
  }
}

class AppErrorFormatter {
  static const List<String> _internetMarkers = [
    'timeoutexception',
    'future not completed',
    'socketexception',
    'failed host lookup',
    'connection refused',
    'connection reset',
    'connection closed',
    'connection aborted',
    'network is unreachable',
    'software caused connection abort',
    'broken pipe',
    'clientexception',
    'handshakeexception',
    'no internet',
    'connection timed out',
    'unable to reach',
  ];

  static AppErrorInfo describe(Object error) {
    if (error is ApiException) {
      return _fromApiException(error);
    }
    if (error is LocationServiceException) {
      return AppErrorInfo(
        kind: AppErrorKind.location,
        title: 'Location Issue',
        message: error.message,
      );
    }
    if (error is TimeoutException) {
      return const AppErrorInfo(
        kind: AppErrorKind.internet,
        title: 'Internet Timeout',
        message: 'Connection timed out. Please check your internet connection and try again.',
      );
    }
    if (error is SocketException ||
        error is HandshakeException ||
        error is http.ClientException ||
        error is HttpException) {
      return const AppErrorInfo(
        kind: AppErrorKind.internet,
        title: 'Internet Connection Error',
        message: 'No internet connection or server unreachable. Check your Wi-Fi or mobile data and try again.',
      );
    }
    if (error is FormatException) {
      return const AppErrorInfo(
        kind: AppErrorKind.server,
        title: 'Server Response Error',
        message: 'Received an unexpected response from the server. Please try again.',
      );
    }
    if (error is PlatformException) {
      final msg = (error.message ?? '').trim();
      return AppErrorInfo(
        kind: error.code.contains('LOCATION') || error.code.contains('GPS')
            ? AppErrorKind.location
            : AppErrorKind.unknown,
        title: error.code.contains('LOCATION') || error.code.contains('GPS')
            ? 'Location Issue'
            : 'Device Error',
        message: msg.isNotEmpty ? _ensurePeriod(msg) : 'Could not complete device request. Please try again.',
      );
    }

    final raw = error
        .toString()
        .replaceFirst(RegExp(r'^Exception:\s*'), '')
        .replaceFirst(RegExp(r'^FormatException:\s*'), '')
        .trim();
    final lower = raw.toLowerCase();

    if (_internetMarkers.any(lower.contains)) {
      if (lower.contains('timeout') || lower.contains('future not completed')) {
        return const AppErrorInfo(
          kind: AppErrorKind.internet,
          title: 'Internet Timeout',
          message: 'Request timed out. Please check your internet connection and try again.',
        );
      }
      return const AppErrorInfo(
        kind: AppErrorKind.internet,
        title: 'Internet Connection Error',
        message: 'Unable to connect to Pure H2O. Please check your Wi-Fi or mobile data and try again.',
      );
    }

    if (raw.isEmpty || lower.contains('instance of') || lower.contains('stack')) {
      return const AppErrorInfo(
        kind: AppErrorKind.unknown,
        title: 'Something Went Wrong',
        message: 'Unable to complete your request right now. Please try again.',
      );
    }

    return AppErrorInfo(
      kind: AppErrorKind.unknown,
      title: 'Action Failed',
      message: _ensurePeriod(raw),
    );
  }

  static AppErrorInfo _fromApiException(ApiException error) {
    final msg = error.message.trim();
    final lower = msg.toLowerCase();
    if (error.kind == AppErrorKind.internet || _internetMarkers.any(lower.contains)) {
      return AppErrorInfo(
        kind: AppErrorKind.internet,
        title: lower.contains('timed out') ? 'Internet Timeout' : 'Internet Connection Error',
        message: msg.isNotEmpty
            ? _ensurePeriod(msg)
            : 'No internet connection. Please check your Wi-Fi or mobile data and try again.',
      );
    }
    if (error.kind == AppErrorKind.server || (error.statusCode != null && error.statusCode! >= 500)) {
      return AppErrorInfo(
        kind: AppErrorKind.server,
        title: 'Server Unavailable',
        message: msg.isNotEmpty && !lower.startsWith('request failed (http')
            ? _ensurePeriod(msg)
            : 'Our server is temporarily unavailable. Please try again shortly.',
      );
    }
    return AppErrorInfo(
      kind: AppErrorKind.validation,
      title: 'Request Not Completed',
      message: msg.isNotEmpty ? _ensurePeriod(msg) : 'Please check your input and try again.',
    );
  }

  static String formatMessage(Object error) => describe(error).message;

  static String _ensurePeriod(String value) {
    if (value.isEmpty) return value;
    final last = value[value.length - 1];
    if (last == '.' || last == '!' || last == '?') return value;
    return '$value.';
  }
}

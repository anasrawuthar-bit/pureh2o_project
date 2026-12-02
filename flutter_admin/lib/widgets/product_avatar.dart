import 'package:cached_network_image/cached_network_image.dart';
import 'package:flutter/material.dart';

import '../core/app_theme.dart';

String resolveMediaUrl(String serverUrl, String rawPath) {
  final cleaned = rawPath.trim();
  if (cleaned.isEmpty) return '';
  if (cleaned.startsWith('http://') || cleaned.startsWith('https://')) {
    return cleaned;
  }
  final base = serverUrl.endsWith('/') ? serverUrl : '$serverUrl/';
  final rel = cleaned.startsWith('/') ? cleaned.substring(1) : cleaned;
  return '$base$rel';
}

class ProductPhotoThumb extends StatelessWidget {
  final String serverUrl;
  final String rawImageUrl;
  final double size;
  final double radius;
  final IconData fallbackIcon;

  const ProductPhotoThumb({
    super.key,
    required this.serverUrl,
    required this.rawImageUrl,
    this.size = 48,
    this.radius = 12,
    this.fallbackIcon = Icons.water_drop_rounded,
  });

  @override
  Widget build(BuildContext context) {
    final fullUrl = resolveMediaUrl(serverUrl, rawImageUrl);
    return Container(
      width: size,
      height: size,
      clipBehavior: Clip.antiAlias,
      decoration: BoxDecoration(
        color: AppTheme.oceanSoft,
        borderRadius: BorderRadius.circular(radius),
        border: Border.all(color: AppTheme.border),
      ),
      child: fullUrl.isEmpty
          ? Icon(fallbackIcon, color: AppTheme.oceanPrimary, size: size * 0.48)
          : CachedNetworkImage(
              imageUrl: fullUrl,
              fit: BoxFit.cover,
              placeholder: (_, __) => Container(
                color: AppTheme.oceanSoft,
                alignment: Alignment.center,
                child: Icon(fallbackIcon, color: AppTheme.oceanPrimary.withValues(alpha: 0.45), size: size * 0.42),
              ),
              errorWidget: (_, __, ___) => Center(
                child: Icon(fallbackIcon, color: AppTheme.oceanPrimary, size: size * 0.48),
              ),
            ),
    );
  }
}

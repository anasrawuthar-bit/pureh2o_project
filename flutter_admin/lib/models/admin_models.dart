double _toDouble(dynamic value, [double fallback = 0]) {
  if (value == null) return fallback;
  if (value is num) return value.toDouble();
  return double.tryParse(value.toString()) ?? fallback;
}

int _toInt(dynamic value, [int fallback = 0]) {
  if (value == null) return fallback;
  if (value is int) return value;
  if (value is num) return value.toInt();
  return int.tryParse(value.toString()) ?? fallback;
}

int? _toNullableInt(dynamic value) {
  if (value == null) return null;
  if (value is int) return value;
  if (value is num) return value.toInt();
  return int.tryParse(value.toString());
}

bool _toBool(dynamic value, [bool fallback = false]) {
  if (value == null) return fallback;
  if (value is bool) return value;
  if (value is num) return value != 0;
  final s = value.toString().trim().toLowerCase();
  if (s == 'true' || s == '1' || s == 'yes') return true;
  if (s == 'false' || s == '0' || s == 'no') return false;
  return fallback;
}

String _str(dynamic value, [String fallback = '']) {
  if (value == null) return fallback;
  final out = value.toString();
  return out == 'null' ? fallback : out;
}

class AdminProfile {
  final int id;
  final String username;
  final String email;
  final String phone;
  final String address;
  final bool isApproved;
  final bool isActive;
  final bool isStaff;
  final bool isSuperuser;
  final int spareAlertLeadDays;
  final String logoUrl;
  final int unreadCount;

  const AdminProfile({
    required this.id,
    required this.username,
    required this.email,
    required this.phone,
    required this.address,
    required this.isApproved,
    required this.isActive,
    required this.isStaff,
    required this.isSuperuser,
    required this.spareAlertLeadDays,
    required this.logoUrl,
    required this.unreadCount,
  });

  factory AdminProfile.fromJson(Map<String, dynamic> json) {
    return AdminProfile(
      id: _toInt(json['id']),
      username: _str(json['username']),
      email: _str(json['email']),
      phone: _str(json['phone']),
      address: _str(json['address']),
      isApproved: _toBool(json['is_approved'], true),
      isActive: _toBool(json['is_active'], true),
      isStaff: _toBool(json['is_staff']),
      isSuperuser: _toBool(json['is_superuser']),
      spareAlertLeadDays: _toInt(json['spare_alert_lead_days'], 7),
      logoUrl: _str(json['logo_url'] ?? json['logo']),
      unreadCount: _toInt(json['unread_count']),
    );
  }
}

class SpareAlertItem {
  final int spareId;
  final int clientProductId;
  final int clientId;
  final String clientUsername;
  final String clientPhone;
  final String clientAddress;
  final String productName;
  final String productImage;
  final String spareName;
  final String dueDate;
  final int daysLeft;
  final int daysOverdue;
  final String status;
  final String whatsappUrl;
  final String mapsUrl;
  final String clientResponse;
  final String clientResponseNote;
  final String scheduledDate;

  const SpareAlertItem({
    required this.spareId,
    required this.clientProductId,
    required this.clientId,
    required this.clientUsername,
    required this.clientPhone,
    required this.clientAddress,
    required this.productName,
    required this.productImage,
    required this.spareName,
    required this.dueDate,
    required this.daysLeft,
    required this.daysOverdue,
    required this.status,
    required this.whatsappUrl,
    required this.mapsUrl,
    required this.clientResponse,
    required this.clientResponseNote,
    required this.scheduledDate,
  });

  factory SpareAlertItem.fromJson(Map<String, dynamic> json) {
    return SpareAlertItem(
      spareId: _toInt(json['spare_id'] ?? json['id']),
      clientProductId: _toInt(json['client_product_id']),
      clientId: _toInt(json['client_id']),
      clientUsername: _str(json['client_username'] ?? json['client_name']),
      clientPhone: _str(json['client_phone']),
      clientAddress: _str(json['client_address']),
      productName: _str(json['product_name']),
      productImage: _str(json['product_image'] ?? json['primary_image_url']),
      spareName: _str(json['spare_name']),
      dueDate: _str(json['due_date'] ?? json['next_change']),
      daysLeft: _toInt(json['days_left']),
      daysOverdue: _toInt(json['days_overdue']),
      status: _str(json['status'], 'due_soon'),
      whatsappUrl: _str(json['whatsapp_url']),
      mapsUrl: _str(json['maps_url']),
      clientResponse: _str(json['client_response']),
      clientResponseNote: _str(json['client_response_note'] ?? json['response_note']),
      scheduledDate: _str(json['scheduled_date']),
    );
  }
}

class AdminNotificationItem {
  final int id;
  final String title;
  final String message;
  final String notificationType;
  final bool isRead;
  final String createdAt;
  final String redirectUrl;

  const AdminNotificationItem({
    required this.id,
    required this.title,
    required this.message,
    required this.notificationType,
    required this.isRead,
    required this.createdAt,
    required this.redirectUrl,
  });

  factory AdminNotificationItem.fromJson(Map<String, dynamic> json) {
    return AdminNotificationItem(
      id: _toInt(json['id']),
      title: _str(json['title'], 'Notification'),
      message: _str(json['message']),
      notificationType: _str(json['notification_type']),
      isRead: _toBool(json['is_read']),
      createdAt: _str(json['created_at']),
      redirectUrl: _str(json['redirect_url']),
    );
  }
}

class AdminDashboardData {
  final int totalClients;
  final int assignedClientsCount;
  final int pendingApprovalCount;
  final int blockedClientsCount;
  final int totalProducts;
  final int pendingServicesCount;
  final int inProgressServicesCount;
  final int completedServicesCount;
  final int overdueAlertsCount;
  final int dueSoonAlertsCount;
  final int unreadNotifications;
  final int leadDays;
  final List<SpareAlertItem> spareAlerts;
  final List<AdminNotificationItem> unreadItems;

  const AdminDashboardData({
    required this.totalClients,
    required this.assignedClientsCount,
    required this.pendingApprovalCount,
    required this.blockedClientsCount,
    required this.totalProducts,
    required this.pendingServicesCount,
    required this.inProgressServicesCount,
    required this.completedServicesCount,
    required this.overdueAlertsCount,
    required this.dueSoonAlertsCount,
    required this.unreadNotifications,
    required this.leadDays,
    required this.spareAlerts,
    required this.unreadItems,
  });

  factory AdminDashboardData.fromJson(Map<String, dynamic> json) {
    final counts = json['counts'] is Map ? Map<String, dynamic>.from(json['counts']) : json;
    final alertsRaw = (json['spare_alerts'] as List?) ?? const [];
    final unreadRaw = (json['unread_items'] as List?) ??
        (json['recent_notifications'] as List?) ??
        const [];
    return AdminDashboardData(
      totalClients: _toInt(counts['total_clients']),
      assignedClientsCount: _toInt(counts['assigned_clients_count'] ?? counts['assigned_clients']),
      pendingApprovalCount: _toInt(counts['pending_approval_count'] ?? counts['pending_clients']),
      blockedClientsCount: _toInt(counts['blocked_clients_count'] ?? counts['blocked_clients']),
      totalProducts: _toInt(counts['total_products']),
      pendingServicesCount: _toInt(counts['pending_services_count'] ?? counts['pending_services']),
      inProgressServicesCount: _toInt(counts['in_progress_services_count'] ?? counts['in_progress_services']),
      completedServicesCount: _toInt(counts['completed_services_count'] ?? counts['completed_services']),
      overdueAlertsCount: _toInt(counts['overdue_alerts_count'] ?? counts['overdue_alerts']),
      dueSoonAlertsCount: _toInt(counts['due_soon_alerts_count'] ?? counts['due_soon_alerts']),
      unreadNotifications: _toInt(counts['unread_notifications'] ?? json['unread_notifications']),
      leadDays: _toInt(counts['lead_days'] ?? json['lead_days'], 7),
      spareAlerts: alertsRaw
          .whereType<Map>()
          .map((e) => SpareAlertItem.fromJson(Map<String, dynamic>.from(e)))
          .toList(),
      unreadItems: unreadRaw
          .whereType<Map>()
          .map((e) => AdminNotificationItem.fromJson(Map<String, dynamic>.from(e)))
          .toList(),
    );
  }
}

class ClientWarrantyItem {
  final int id;
  final String name;
  final int warrantyPeriodValue;
  final String warrantyPeriodUnit;
  final String warrantyPeriodLabel;
  final String warrantyStartDate;
  final String warrantyEndDate;
  final String status;
  final int daysLeft;
  final bool isCovered;
  final int replacedCount;
  final String lastReplacementDate;
  final String lastNote;

  const ClientWarrantyItem({
    required this.id,
    required this.name,
    required this.warrantyPeriodValue,
    required this.warrantyPeriodUnit,
    required this.warrantyPeriodLabel,
    required this.warrantyStartDate,
    required this.warrantyEndDate,
    required this.status,
    required this.daysLeft,
    required this.isCovered,
    required this.replacedCount,
    required this.lastReplacementDate,
    required this.lastNote,
  });

  factory ClientWarrantyItem.fromJson(Map<String, dynamic> json) {
    final val = _toInt(json['warranty_period_value'], 1);
    final unit = _str(json['warranty_period_unit'], 'years');
    return ClientWarrantyItem(
      id: _toInt(json['id']),
      name: _str(json['name'] ?? json['component_name']),
      warrantyPeriodValue: val,
      warrantyPeriodUnit: unit,
      warrantyPeriodLabel: _str(json['warranty_period_label'], '$val $unit'),
      warrantyStartDate: _str(json['warranty_start_date']),
      warrantyEndDate: _str(json['warranty_end_date']),
      status: _str(json['status'] ?? json['warranty_status']),
      daysLeft: _toInt(json['days_left']),
      isCovered: _toBool(json['is_covered'], true),
      replacedCount: _toInt(json['replaced_count']),
      lastReplacementDate: _str(json['last_replacement_date']),
      lastNote: _str(json['last_note']),
    );
  }
}

class AdminAssignedProduct {
  final int id;
  final int productId;
  final int? variantId;
  final String variantName;
  final String productName;
  final String productImage;
  final String assignedDate;
  final String usageLocation;
  final String installationLabel;
  final String installationAddress;
  final String assignmentDisplayName;
  final bool warrantyEnabled;
  final String warrantyStartDate;
  final String warrantyEndDate;
  final String warrantyStatus;
  final List<ClientWarrantyItem> warrantyItems;

  const AdminAssignedProduct({
    required this.id,
    required this.productId,
    required this.variantId,
    required this.variantName,
    required this.productName,
    required this.productImage,
    required this.assignedDate,
    required this.usageLocation,
    required this.installationLabel,
    required this.installationAddress,
    required this.assignmentDisplayName,
    required this.warrantyEnabled,
    required this.warrantyStartDate,
    required this.warrantyEndDate,
    required this.warrantyStatus,
    required this.warrantyItems,
  });

  String get displayTitle {
    if (assignmentDisplayName.isNotEmpty) return assignmentDisplayName;
    if (installationLabel.isNotEmpty) return '$productName ($installationLabel)';
    return productName;
  }

  factory AdminAssignedProduct.fromJson(Map<String, dynamic> json) {
    final warrantyRaw = (json['warranty_items'] as List?) ?? const [];
    return AdminAssignedProduct(
      id: _toInt(json['client_product_id'] ?? json['id']),
      productId: _toInt(json['product_id'] ?? (json['product'] is Map ? json['product']['id'] : json['product'])),
      variantId: _toNullableInt(json['variant_id']),
      variantName: _str(json['variant_name']),
      productName: _str(json['product_name'] ?? (json['product'] is Map ? json['product']['name'] : '')),
      productImage: _str(json['product_image'] ?? json['primary_image_url']),
      assignedDate: _str(json['assigned_date']),
      usageLocation: _str(json['usage_location']),
      installationLabel: _str(json['installation_label']),
      installationAddress: _str(json['installation_address']),
      assignmentDisplayName: _str(json['assignment_display_name']),
      warrantyEnabled: _toBool(json['warranty_enabled']),
      warrantyStartDate: _str(json['warranty_start_date']),
      warrantyEndDate: _str(json['warranty_end_date']),
      warrantyStatus: _str(json['warranty_status']),
      warrantyItems: warrantyRaw
          .whereType<Map>()
          .map((e) => ClientWarrantyItem.fromJson(Map<String, dynamic>.from(e)))
          .toList(),
    );
  }
}

class AdminClientItem {
  final int id;
  final String username;
  final String email;
  final String phone;
  final String address;
  final String location;
  final bool isApproved;
  final bool isActive;
  final bool isBlocked;
  final int unreadNotifications;
  final int assignedProductsCount;
  final List<AdminAssignedProduct> assignedProducts;
  final int spareAlertsCount;
  final int overdueAlertsCount;
  final String createdAt;
  final int spareAlertLeadDays;

  const AdminClientItem({
    required this.id,
    required this.username,
    required this.email,
    required this.phone,
    required this.address,
    required this.location,
    required this.isApproved,
    required this.isActive,
    required this.isBlocked,
    required this.unreadNotifications,
    required this.assignedProductsCount,
    required this.assignedProducts,
    required this.spareAlertsCount,
    required this.overdueAlertsCount,
    required this.createdAt,
    required this.spareAlertLeadDays,
  });

  factory AdminClientItem.fromJson(Map<String, dynamic> json) {
    final productsRaw = (json['assigned_products'] as List?) ?? const [];
    return AdminClientItem(
      id: _toInt(json['id']),
      username: _str(json['username']),
      email: _str(json['email']),
      phone: _str(json['phone']),
      address: _str(json['address']),
      location: _str(json['location']),
      isApproved: _toBool(json['is_approved']),
      isActive: _toBool(json['is_active'], true),
      isBlocked: _toBool(json['is_blocked'], !_toBool(json['is_active'], true)),
      unreadNotifications: _toInt(json['unread_notifications']),
      assignedProductsCount: _toInt(json['assigned_products_count'], productsRaw.length),
      assignedProducts: productsRaw
          .whereType<Map>()
          .map((e) => AdminAssignedProduct.fromJson(Map<String, dynamic>.from(e)))
          .toList(),
      spareAlertsCount: _toInt(json['spare_alerts_count']),
      overdueAlertsCount: _toInt(json['overdue_alerts_count']),
      createdAt: _str(json['created_at'] ?? json['date_joined']),
      spareAlertLeadDays: _toInt(json['spare_alert_lead_days'], 7),
    );
  }
}

class SpareTemplateItem {
  final int id;
  final String name;
  final String duration;
  final int durationDays;

  const SpareTemplateItem({
    required this.id,
    required this.name,
    required this.duration,
    required this.durationDays,
  });

  factory SpareTemplateItem.fromJson(Map<String, dynamic> json) {
    return SpareTemplateItem(
      id: _toInt(json['id']),
      name: _str(json['name']),
      duration: _str(json['duration'], 'Monthly'),
      durationDays: _toInt(json['duration_days'], 30),
    );
  }
}

class ProductSpare {
  final int id;
  final int? templateId;
  final String name;
  final String duration;
  final int durationDays;

  const ProductSpare({
    required this.id,
    this.templateId,
    required this.name,
    required this.duration,
    required this.durationDays,
  });

  factory ProductSpare.fromJson(Map<String, dynamic> json) {
    return ProductSpare(
      id: _toInt(json['id']),
      templateId: _toNullableInt(json['template']),
      name: _str(json['name']),
      duration: _str(json['duration'], 'Custom'),
      durationDays: _toInt(json['duration_days'], 90),
    );
  }

  Map<String, dynamic> toPayload() => {
        if (templateId != null) 'template_id': templateId,
        'name': name,
        'duration': duration,
        'duration_days': durationDays,
      };
}

class ProductVariant {
  final int id;
  final String name;
  final String colorCode;
  final String sku;
  final String image;
  final bool isActive;

  const ProductVariant({
    required this.id,
    required this.name,
    required this.colorCode,
    required this.sku,
    required this.image,
    required this.isActive,
  });

  factory ProductVariant.fromJson(Map<String, dynamic> json) {
    return ProductVariant(
      id: _toInt(json['id']),
      name: _str(json['name']),
      colorCode: _str(json['color_code'], '#FFFFFF'),
      sku: _str(json['sku']),
      image: _str(json['image']),
      isActive: _toBool(json['is_active'], true),
    );
  }
}

class ProductWarrantyComponent {
  final int id;
  final String name;
  final int warrantyPeriodValue;
  final String warrantyPeriodUnit;
  final bool includeByDefault;

  const ProductWarrantyComponent({
    required this.id,
    required this.name,
    required this.warrantyPeriodValue,
    required this.warrantyPeriodUnit,
    required this.includeByDefault,
  });

  factory ProductWarrantyComponent.fromJson(Map<String, dynamic> json) {
    return ProductWarrantyComponent(
      id: _toInt(json['id']),
      name: _str(json['name']),
      warrantyPeriodValue: _toInt(json['warranty_period_value'], 1),
      warrantyPeriodUnit: _str(json['warranty_period_unit'], 'years'),
      includeByDefault: _toBool(json['include_by_default'], true),
    );
  }

  Map<String, dynamic> toPayload() => {
        'name': name,
        'warranty_period_value': warrantyPeriodValue,
        'warranty_period_unit': warrantyPeriodUnit,
        'include_by_default': includeByDefault,
      };
}

class CatalogProduct {
  final int id;
  final String name;
  final String description;
  final String image;
  final String primaryImageUrl;
  final String createdAt;
  final List<ProductSpare> spares;
  final List<ProductVariant> variants;
  final List<ProductWarrantyComponent> warrantyComponents;

  const CatalogProduct({
    required this.id,
    required this.name,
    required this.description,
    required this.image,
    required this.primaryImageUrl,
    required this.createdAt,
    required this.spares,
    required this.variants,
    required this.warrantyComponents,
  });

  String get displayImage {
    if (primaryImageUrl.isNotEmpty) return primaryImageUrl;
    if (image.isNotEmpty) return image;
    for (final v in variants) {
      if (v.isActive && v.image.isNotEmpty) return v.image;
    }
    return '';
  }

  factory CatalogProduct.fromJson(Map<String, dynamic> json) {
    final sparesRaw = (json['spares'] as List?) ?? const [];
    final variantsRaw = (json['variants'] as List?) ?? const [];
    final warrantyRaw = (json['warranty_components'] as List?) ?? const [];
    return CatalogProduct(
      id: _toInt(json['id']),
      name: _str(json['name']),
      description: _str(json['description']),
      image: _str(json['image']),
      primaryImageUrl: _str(json['primary_image_url'] ?? json['image']),
      createdAt: _str(json['created_at']),
      spares: sparesRaw
          .whereType<Map>()
          .map((e) => ProductSpare.fromJson(Map<String, dynamic>.from(e)))
          .toList(),
      variants: variantsRaw
          .whereType<Map>()
          .map((e) => ProductVariant.fromJson(Map<String, dynamic>.from(e)))
          .toList(),
      warrantyComponents: warrantyRaw
          .whereType<Map>()
          .map((e) => ProductWarrantyComponent.fromJson(Map<String, dynamic>.from(e)))
          .toList(),
    );
  }
}

class ClientMaintenanceSpare {
  final int spareId;
  final String spareName;
  final String durationLabel;
  final int durationDays;
  final String nextChange;
  final String scheduledDate;
  final int daysLeft;
  final int daysOverdue;
  final String status;
  final int replaceCount;
  final String lastReplacedDate;
  final String lastReplacedBy;
  final String clientResponse;
  final String clientResponseNote;
  final String approvalStatus;

  const ClientMaintenanceSpare({
    required this.spareId,
    required this.spareName,
    required this.durationLabel,
    required this.durationDays,
    required this.nextChange,
    required this.scheduledDate,
    required this.daysLeft,
    required this.daysOverdue,
    required this.status,
    required this.replaceCount,
    required this.lastReplacedDate,
    required this.lastReplacedBy,
    required this.clientResponse,
    required this.clientResponseNote,
    required this.approvalStatus,
  });

  factory ClientMaintenanceSpare.fromJson(Map<String, dynamic> json) {
    return ClientMaintenanceSpare(
      spareId: _toInt(json['spare_id'] ?? json['id']),
      spareName: _str(json['spare_name'] ?? json['name']),
      durationLabel: _str(json['duration']),
      durationDays: _toInt(json['duration_days']),
      nextChange: _str(json['next_change']),
      scheduledDate: _str(json['scheduled_date']),
      daysLeft: _toInt(json['days_left']),
      daysOverdue: _toInt(json['days_overdue'] ??
          ((_toInt(json['actual_days_left']) < 0) ? -_toInt(json['actual_days_left']) : 0)),
      status: _str(json['status']),
      replaceCount: _toInt(json['replace_count']),
      lastReplacedDate: _str(json['last_replaced_date']),
      lastReplacedBy: _str(json['last_replaced_by']),
      clientResponse: _str(json['client_response']),
      clientResponseNote: _str(json['response_note'] ?? json['client_response_note']),
      approvalStatus: _str(json['approval_status']),
    );
  }
}

class ClientMaintenanceDetail {
  final int clientProductId;
  final String productName;
  final String productImage;
  final String assignedDate;
  final String usageLocation;
  final String installationAddress;
  final List<ClientMaintenanceSpare> spares;
  final List<ClientWarrantyItem> warrantyItems;

  const ClientMaintenanceDetail({
    required this.clientProductId,
    required this.productName,
    required this.productImage,
    required this.assignedDate,
    required this.usageLocation,
    required this.installationAddress,
    required this.spares,
    required this.warrantyItems,
  });

  factory ClientMaintenanceDetail.fromJson(Map<String, dynamic> json) {
    final prod = json['product'] is Map ? Map<String, dynamic>.from(json['product']) : const <String, dynamic>{};
    final spareRaw = (json['spare_info'] as List?) ?? const [];
    final wRaw = (json['warranty_items'] as List?) ?? const [];
    return ClientMaintenanceDetail(
      clientProductId: _toInt(json['id'] ?? json['client_product_id']),
      productName: _str(json['product_name'] ?? prod['name']),
      productImage: _str(json['product_image'] ?? prod['primary_image_url'] ?? prod['image']),
      assignedDate: _str(json['assigned_date']),
      usageLocation: _str(json['usage_location']),
      installationAddress: _str(json['installation_address']),
      spares: spareRaw
          .whereType<Map>()
          .map((e) => ClientMaintenanceSpare.fromJson(Map<String, dynamic>.from(e)))
          .toList(),
      warrantyItems: wRaw
          .whereType<Map>()
          .map((e) => ClientWarrantyItem.fromJson(Map<String, dynamic>.from(e)))
          .toList(),
    );
  }
}

class ServiceTypeItem {
  final int id;
  final String name;

  const ServiceTypeItem({required this.id, required this.name});

  factory ServiceTypeItem.fromJson(Map<String, dynamic> json) {
    return ServiceTypeItem(
      id: _toInt(json['id']),
      name: _str(json['name']),
    );
  }
}

class TechnicianItem {
  final int id;
  final String name;
  final String phone;
  final bool isActive;
  final String notes;
  final String createdAt;

  const TechnicianItem({
    required this.id,
    required this.name,
    required this.phone,
    required this.isActive,
    required this.notes,
    required this.createdAt,
  });

  factory TechnicianItem.fromJson(Map<String, dynamic> json) {
    return TechnicianItem(
      id: _toInt(json['id']),
      name: _str(json['name']),
      phone: _str(json['phone']),
      isActive: _toBool(json['is_active'], true),
      notes: _str(json['notes']),
      createdAt: _str(json['created_at']),
    );
  }
}

class ServiceJobItem {
  final int id;
  final int clientId;
  final String clientName;
  final String clientPhone;
  final String clientAddress;
  final int? clientProductId;
  final String machineName;
  final String serviceType;
  final List<String> serviceTypes;
  final int? technicianId;
  final String technicianName;
  final String technicianPhone;
  final String scheduledDate;
  final String status;
  final String statusDisplay;
  final double amount;
  final String paymentStatus;
  final String paymentMethod;
  final String clientComplaint;
  final String workNotes;
  final String createdAt;
  final String completedAt;

  const ServiceJobItem({
    required this.id,
    required this.clientId,
    required this.clientName,
    required this.clientPhone,
    required this.clientAddress,
    this.clientProductId,
    required this.machineName,
    required this.serviceType,
    required this.serviceTypes,
    this.technicianId,
    required this.technicianName,
    required this.technicianPhone,
    required this.scheduledDate,
    required this.status,
    required this.statusDisplay,
    required this.amount,
    required this.paymentStatus,
    required this.paymentMethod,
    required this.clientComplaint,
    required this.workNotes,
    required this.createdAt,
    required this.completedAt,
  });

  String get displayServiceType {
    if (serviceTypes.isNotEmpty) return serviceTypes.join(', ');
    if (serviceType.isNotEmpty) return serviceType;
    return 'Service';
  }

  factory ServiceJobItem.fromJson(Map<String, dynamic> json) {
    final stList = ((json['service_types'] as List?) ?? const [])
        .map((e) => _str(e).trim())
        .where((e) => e.isNotEmpty)
        .toList();
    return ServiceJobItem(
      id: _toInt(json['id']),
      clientId: _toInt(json['client'] ?? json['client_id']),
      clientName: _str(json['client_name'] ?? json['client_username']),
      clientPhone: _str(json['client_phone']),
      clientAddress: _str(json['client_address']),
      clientProductId: _toNullableInt(json['client_product'] ?? json['client_product_id']),
      machineName: _str(json['machine_display'] ?? json['machine_name'] ?? json['product_name']),
      serviceType: _str(json['service_types_display'] ?? json['service_type']),
      serviceTypes: stList,
      technicianId: _toNullableInt(json['technician'] ?? json['technician_id']),
      technicianName: _str(json['technician_name']),
      technicianPhone: _str(json['technician_phone']),
      scheduledDate: _str(json['scheduled_date']),
      status: _str(json['status'], 'pending'),
      statusDisplay: _str(json['status_display'] ?? json['status'], 'pending'),
      amount: _toDouble(json['amount']),
      paymentStatus: _str(json['payment_status'], 'pending'),
      paymentMethod: _str(json['payment_method'], 'cash'),
      clientComplaint: _str(json['client_complaint']),
      workNotes: _str(json['work_notes'] ?? json['notes']),
      createdAt: _str(json['created_at']),
      completedAt: _str(json['completed_at']),
    );
  }
}

class ProductFilterOption {
  final int id;
  final String name;

  const ProductFilterOption({required this.id, required this.name});

  factory ProductFilterOption.fromJson(Map<String, dynamic> json) {
    return ProductFilterOption(
      id: _toInt(json['id']),
      name: _str(json['name']),
    );
  }
}

class PartsSalesItem {
  final String spareName;
  final int count;

  const PartsSalesItem({required this.spareName, required this.count});

  factory PartsSalesItem.fromJson(Map<String, dynamic> json) {
    return PartsSalesItem(
      spareName: _str(json['spare_name'] ?? json['name']),
      count: _toInt(json['count'] ?? json['total']),
    );
  }
}

class AssignmentReportRow {
  final int id;
  final int clientId;
  final String clientName;
  final String clientPhone;
  final int productId;
  final String productName;
  final String productImage;
  final String assignedDate;
  final String usageLocation;
  final String installationLabel;
  final String installationAddress;
  final bool isActive;
  final String warrantyStatus;
  final String warrantyEndDate;

  const AssignmentReportRow({
    required this.id,
    required this.clientId,
    required this.clientName,
    required this.clientPhone,
    required this.productId,
    required this.productName,
    required this.productImage,
    required this.assignedDate,
    required this.usageLocation,
    required this.installationLabel,
    required this.installationAddress,
    required this.isActive,
    required this.warrantyStatus,
    required this.warrantyEndDate,
  });

  factory AssignmentReportRow.fromJson(Map<String, dynamic> json) {
    return AssignmentReportRow(
      id: _toInt(json['id'] ?? json['client_product_id']),
      clientId: _toInt(json['client_id']),
      clientName: _str(json['client_name'] ?? json['client_username']),
      clientPhone: _str(json['client_phone']),
      productId: _toInt(json['product_id']),
      productName: _str(json['product_name']),
      productImage: _str(json['product_image'] ?? json['primary_image_url']),
      assignedDate: _str(json['assigned_date']),
      usageLocation: _str(json['usage_location']),
      installationLabel: _str(json['installation_label']),
      installationAddress: _str(json['installation_address']),
      isActive: _toBool(json['is_active'] ?? json['client_is_active'], true),
      warrantyStatus: _str(json['warranty_status']),
      warrantyEndDate: _str(json['warranty_end_date']),
    );
  }
}

class AssignmentReportData {
  final int totalClients;
  final int totalAssignments;
  final int totalProducts;
  final int activeAssignments;
  final int inactiveAssignments;
  final int filteredCount;
  final List<PartsSalesItem> partsSalesItems;
  final List<ProductFilterOption> productsFilter;
  final List<AssignmentReportRow> assignments;

  const AssignmentReportData({
    required this.totalClients,
    required this.totalAssignments,
    required this.totalProducts,
    required this.activeAssignments,
    required this.inactiveAssignments,
    required this.filteredCount,
    required this.partsSalesItems,
    required this.productsFilter,
    required this.assignments,
  });

  factory AssignmentReportData.fromJson(Map<String, dynamic> json) {
    final summary = json['filtered_summary'] is Map
        ? Map<String, dynamic>.from(json['filtered_summary'])
        : json;
    final partsRaw = (json['parts_sales_items'] as List?) ??
        (json['top_parts_sales'] as List?) ??
        const [];
    final filterRaw = (json['products_filter'] as List?) ?? const [];
    final rowsRaw = (json['assignments'] as List?) ?? const [];
    return AssignmentReportData(
      totalClients: _toInt(json['total_clients'] ?? summary['total_clients']),
      totalAssignments: _toInt(json['total_assignments'] ?? summary['total_assignments']),
      totalProducts: _toInt(json['total_products'] ?? summary['total_products']),
      activeAssignments: _toInt(summary['active_assignments'] ?? json['active_assignments']),
      inactiveAssignments: _toInt(summary['inactive_assignments'] ?? json['inactive_assignments']),
      filteredCount: _toInt(summary['filtered_count'], rowsRaw.length),
      partsSalesItems: partsRaw
          .whereType<Map>()
          .map((e) => PartsSalesItem.fromJson(Map<String, dynamic>.from(e)))
          .toList(),
      productsFilter: filterRaw
          .whereType<Map>()
          .map((e) => ProductFilterOption.fromJson(Map<String, dynamic>.from(e)))
          .toList(),
      assignments: rowsRaw
          .whereType<Map>()
          .map((e) => AssignmentReportRow.fromJson(Map<String, dynamic>.from(e)))
          .toList(),
    );
  }
}

class TechnicianMetricItem {
  final int id;
  final String name;
  final String phone;
  final bool isActive;
  final int totalJobs;
  final int completedJobs;
  final int inProgressJobs;
  final int pendingJobs;
  final double completionRate;
  final double paidRevenue;
  final double pendingRevenue;
  final double totalBilled;

  const TechnicianMetricItem({
    required this.id,
    required this.name,
    required this.phone,
    required this.isActive,
    required this.totalJobs,
    required this.completedJobs,
    required this.inProgressJobs,
    required this.pendingJobs,
    required this.completionRate,
    required this.paidRevenue,
    required this.pendingRevenue,
    required this.totalBilled,
  });

  factory TechnicianMetricItem.fromJson(Map<String, dynamic> json) {
    return TechnicianMetricItem(
      id: _toInt(json['id']),
      name: _str(json['name'], 'Technician'),
      phone: _str(json['phone']),
      isActive: _toBool(json['is_active'], true),
      totalJobs: _toInt(json['total_jobs'] ?? json['assigned_jobs']),
      completedJobs: _toInt(json['completed_jobs']),
      inProgressJobs: _toInt(json['in_progress_jobs']),
      pendingJobs: _toInt(json['pending_jobs']),
      completionRate: _toDouble(json['completion_rate']),
      paidRevenue: _toDouble(json['paid_revenue'] ?? json['collected_amount']),
      pendingRevenue: _toDouble(json['pending_revenue'] ?? json['pending_amount']),
      totalBilled: _toDouble(json['total_billed'] ?? json['total_revenue']),
    );
  }
}

class ServiceTypeBreakdownItem {
  final String serviceType;
  final int count;
  final double revenue;

  const ServiceTypeBreakdownItem({
    required this.serviceType,
    required this.count,
    required this.revenue,
  });

  factory ServiceTypeBreakdownItem.fromJson(Map<String, dynamic> json) {
    return ServiceTypeBreakdownItem(
      serviceType: _str(json['service_type'] ?? json['name'], 'Service'),
      count: _toInt(json['count'] ?? json['jobs']),
      revenue: _toDouble(json['revenue'] ?? json['total_revenue']),
    );
  }
}

class ServiceReportData {
  final int totalJobs;
  final int completedJobs;
  final int pendingJobs;
  final int inProgressJobs;
  final int cancelledJobs;
  final double totalRevenue;
  final double paidRevenue;
  final double pendingRevenue;
  final double completionRate;
  final String preset;
  final String startDate;
  final String endDate;
  final List<TechnicianMetricItem> technicianMetrics;
  final List<ServiceTypeBreakdownItem> serviceTypeBreakdown;
  final List<ServiceJobItem> records;

  const ServiceReportData({
    required this.totalJobs,
    required this.completedJobs,
    required this.pendingJobs,
    required this.inProgressJobs,
    required this.cancelledJobs,
    required this.totalRevenue,
    required this.paidRevenue,
    required this.pendingRevenue,
    required this.completionRate,
    required this.preset,
    required this.startDate,
    required this.endDate,
    required this.technicianMetrics,
    required this.serviceTypeBreakdown,
    required this.records,
  });

  factory ServiceReportData.fromJson(Map<String, dynamic> json) {
    final overview = json['overview'] is Map
        ? Map<String, dynamic>.from(json['overview'])
        : json;
    final techRaw = (json['technician_metrics'] as List?) ?? const [];
    final stRaw = (json['service_type_breakdown'] as List?) ?? const [];
    final recRaw = (json['records'] as List?) ?? const [];
    return ServiceReportData(
      totalJobs: _toInt(overview['total_jobs']),
      completedJobs: _toInt(overview['completed_jobs']),
      pendingJobs: _toInt(overview['pending_jobs']),
      inProgressJobs: _toInt(overview['in_progress_jobs']),
      cancelledJobs: _toInt(overview['cancelled_jobs']),
      totalRevenue: _toDouble(overview['total_revenue']),
      paidRevenue: _toDouble(overview['paid_revenue'] ?? overview['collected_revenue']),
      pendingRevenue: _toDouble(overview['pending_revenue'] ?? overview['unpaid_revenue']),
      completionRate: _toDouble(overview['completion_rate']),
      preset: _str(json['preset'], 'this_month'),
      startDate: _str(json['start_date']),
      endDate: _str(json['end_date']),
      technicianMetrics: techRaw
          .whereType<Map>()
          .map((e) => TechnicianMetricItem.fromJson(Map<String, dynamic>.from(e)))
          .toList(),
      serviceTypeBreakdown: stRaw
          .whereType<Map>()
          .map((e) => ServiceTypeBreakdownItem.fromJson(Map<String, dynamic>.from(e)))
          .toList(),
      records: recRaw
          .whereType<Map>()
          .map((e) => ServiceJobItem.fromJson(Map<String, dynamic>.from(e)))
          .toList(),
    );
  }
}

class GalleryPhotoItem {
  final int id;
  final String title;
  final String imageUrl;
  final String createdAt;

  const GalleryPhotoItem({
    required this.id,
    required this.title,
    required this.imageUrl,
    required this.createdAt,
  });

  factory GalleryPhotoItem.fromJson(Map<String, dynamic> json) {
    return GalleryPhotoItem(
      id: _toInt(json['id']),
      title: _str(json['title']),
      imageUrl: _str(json['image_url'] ?? json['image']),
      createdAt: _str(json['created_at']),
    );
  }
}

class WebsiteProductItem {
  final int id;
  final String title;
  final String description;
  final String imageUrl;
  final int position;
  final bool isPublished;
  final bool isHomepageFeatured;

  const WebsiteProductItem({
    required this.id,
    required this.title,
    required this.description,
    required this.imageUrl,
    required this.position,
    required this.isPublished,
    required this.isHomepageFeatured,
  });

  factory WebsiteProductItem.fromJson(Map<String, dynamic> json) {
    return WebsiteProductItem(
      id: _toInt(json['id']),
      title: _str(json['title'] ?? json['name']),
      description: _str(json['description']),
      imageUrl: _str(json['image_url'] ?? json['image']),
      position: _toInt(json['position'] ?? json['sort_order']),
      isPublished: _toBool(json['is_published'] ?? json['is_active'], true),
      isHomepageFeatured: _toBool(json['is_homepage_featured'] ?? json['is_featured']),
    );
  }
}

class AppReleaseItem {
  final int id;
  final String appType;
  final String versionName;
  final int versionCode;
  final int minSupportedVersionCode;
  final String apkUrl;
  final int fileSizeBytes;
  final String releaseNotes;
  final bool isActive;
  final bool isMandatoryUpdate;
  final String createdAt;

  const AppReleaseItem({
    required this.id,
    required this.appType,
    required this.versionName,
    required this.versionCode,
    required this.minSupportedVersionCode,
    required this.apkUrl,
    required this.fileSizeBytes,
    required this.releaseNotes,
    required this.isActive,
    required this.isMandatoryUpdate,
    required this.createdAt,
  });

  String get sizeLabel {
    if (fileSizeBytes <= 0) return '';
    final mb = fileSizeBytes / (1024 * 1024);
    if (mb >= 1) return '${mb.toStringAsFixed(1)} MB';
    return '${(fileSizeBytes / 1024).toStringAsFixed(0)} KB';
  }

  factory AppReleaseItem.fromJson(Map<String, dynamic> json) {
    return AppReleaseItem(
      id: _toInt(json['id']),
      appType: _str(json['app_type'], 'customer'),
      versionName: _str(json['version_name']),
      versionCode: _toInt(json['version_code']),
      minSupportedVersionCode: _toInt(json['min_supported_version_code'], 1),
      apkUrl: _str(json['apk_url'] ?? json['apk_file']),
      fileSizeBytes: _toInt(json['file_size_bytes']),
      releaseNotes: _str(json['release_notes']),
      isActive: _toBool(json['is_active']),
      isMandatoryUpdate: _toBool(json['is_mandatory_update']),
      createdAt: _str(json['created_at']),
    );
  }
}

class WhatsAppStatusData {
  final String status;
  final bool isReady;
  final bool isConnected;
  final String phone;
  final String pushName;
  final String qrCodeDataUrl;
  final String errorMessage;

  const WhatsAppStatusData({
    required this.status,
    required this.isReady,
    required this.isConnected,
    required this.phone,
    required this.pushName,
    required this.qrCodeDataUrl,
    required this.errorMessage,
  });

  factory WhatsAppStatusData.fromJson(Map<String, dynamic> json) {
    final st = _str(json['status'] ?? json['state'], 'unknown').toLowerCase();
    final ready = _toBool(json['ready'] ?? json['is_ready'] ?? json['connected']) ||
        st == 'ready' ||
        st == 'connected';
    return WhatsAppStatusData(
      status: st,
      isReady: ready,
      isConnected: ready || _toBool(json['is_connected']),
      phone: _str(json['phone'] ?? json['number'] ?? json['connected_phone']),
      pushName: _str(json['push_name'] ?? json['name']),
      qrCodeDataUrl: _str(json['qr'] ?? json['qr_code'] ?? json['qr_data_url']),
      errorMessage: _str(json['error'] ?? json['message']),
    );
  }
}

class WhatsAppChatItem {
  final String id;
  final String name;
  final String phone;
  final String lastMessage;
  final String timestampLabel;
  final int unreadCount;

  const WhatsAppChatItem({
    required this.id,
    required this.name,
    required this.phone,
    required this.lastMessage,
    required this.timestampLabel,
    required this.unreadCount,
  });

  factory WhatsAppChatItem.fromJson(Map<String, dynamic> json) {
    return WhatsAppChatItem(
      id: _str(json['id'] ?? json['chat_id'] ?? json['jid']),
      name: _str(json['name'] ?? json['push_name'] ?? json['phone'] ?? json['id'], 'Contact'),
      phone: _str(json['phone'] ?? json['number']),
      lastMessage: _str(json['last_message'] ?? json['body'] ?? json['snippet']),
      timestampLabel: _str(json['timestamp_label'] ?? json['updated_at'] ?? json['timestamp']),
      unreadCount: _toInt(json['unread_count']),
    );
  }
}

class WhatsAppChatMessage {
  final String id;
  final String body;
  final bool fromMe;
  final String timestampLabel;

  const WhatsAppChatMessage({
    required this.id,
    required this.body,
    required this.fromMe,
    required this.timestampLabel,
  });

  factory WhatsAppChatMessage.fromJson(Map<String, dynamic> json) {
    return WhatsAppChatMessage(
      id: _str(json['id']),
      body: _str(json['body'] ?? json['message'] ?? json['text']),
      fromMe: _toBool(json['from_me'] ?? json['fromMe'] ?? json['is_outbound']),
      timestampLabel: _str(json['timestamp_label'] ?? json['created_at'] ?? json['timestamp']),
    );
  }
}

class SupportSettingsModel {
  final String companyName;
  final String supportPhone;
  final String supportPhoneOptional;
  final String supportEmail;
  final String supportAddress;
  final String companyLogoUrl;
  final bool whatsappMessagesEnabled;
  final bool whatsappAssignmentMessagesEnabled;
  final bool whatsappSpareReminderMessagesEnabled;
  final bool whatsappReplacementMessagesEnabled;
  final int whatsappReminderLeadDays;
  final int whatsappMessageDelaySeconds;
  final int whatsappMessageDelayJitterSeconds;
  final String whatsappAssignmentTemplate;
  final String whatsappReminderTemplate;
  final String whatsappReplacementTemplate;

  const SupportSettingsModel({
    required this.companyName,
    required this.supportPhone,
    required this.supportPhoneOptional,
    required this.supportEmail,
    required this.supportAddress,
    required this.companyLogoUrl,
    required this.whatsappMessagesEnabled,
    required this.whatsappAssignmentMessagesEnabled,
    required this.whatsappSpareReminderMessagesEnabled,
    required this.whatsappReplacementMessagesEnabled,
    required this.whatsappReminderLeadDays,
    required this.whatsappMessageDelaySeconds,
    required this.whatsappMessageDelayJitterSeconds,
    required this.whatsappAssignmentTemplate,
    required this.whatsappReminderTemplate,
    required this.whatsappReplacementTemplate,
  });

  factory SupportSettingsModel.fromJson(Map<String, dynamic> json) {
    return SupportSettingsModel(
      companyName: _str(json['company_name'], 'Pure H2O'),
      supportPhone: _str(json['support_phone']),
      supportPhoneOptional: _str(json['support_phone_optional']),
      supportEmail: _str(json['support_email']),
      supportAddress: _str(json['support_address']),
      companyLogoUrl: _str(json['company_logo_url'] ?? json['company_logo_file']),
      whatsappMessagesEnabled: _toBool(json['whatsapp_messages_enabled'], true),
      whatsappAssignmentMessagesEnabled: _toBool(json['whatsapp_assignment_messages_enabled'], true),
      whatsappSpareReminderMessagesEnabled: _toBool(json['whatsapp_spare_reminder_messages_enabled'], true),
      whatsappReplacementMessagesEnabled: _toBool(json['whatsapp_replacement_messages_enabled'], true),
      whatsappReminderLeadDays: _toInt(json['whatsapp_reminder_lead_days'], 7),
      whatsappMessageDelaySeconds: _toInt(json['whatsapp_message_delay_seconds'], 6),
      whatsappMessageDelayJitterSeconds: _toInt(json['whatsapp_message_delay_jitter_seconds'], 4),
      whatsappAssignmentTemplate: _str(json['whatsapp_assignment_message_template']),
      whatsappReminderTemplate: _str(json['whatsapp_reminder_message_template']),
      whatsappReplacementTemplate: _str(json['whatsapp_replacement_message_template']),
    );
  }
}

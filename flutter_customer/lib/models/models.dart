class UserProfile {
  final int id;
  final String username;
  final String email;
  final String phone;
  final String address;
  final String location;
  final String googleMapsUrl;
  final String role;
  final bool isApproved;
  final int spareAlertLeadDays;
  final String logoUrl;

  const UserProfile({
    required this.id,
    required this.username,
    required this.email,
    required this.phone,
    required this.address,
    required this.location,
    required this.googleMapsUrl,
    required this.role,
    required this.isApproved,
    required this.spareAlertLeadDays,
    required this.logoUrl,
  });

  factory UserProfile.fromJson(Map<String, dynamic> json) {
    return UserProfile(
      id: _asInt(json['id']),
      username: _asStr(json['username']),
      email: _asStr(json['email']),
      phone: _asStr(json['phone']),
      address: _asStr(json['address']),
      location: _asStr(json['location']),
      googleMapsUrl: _asStr(json['google_maps_directions_url']),
      role: _asStr(json['role'], fallback: 'client'),
      isApproved: json['is_approved'] == true,
      spareAlertLeadDays: _asInt(json['spare_alert_lead_days'], fallback: 5),
      logoUrl: _asStr(json['logo']),
    );
  }

  Map<String, dynamic> toJson() => {
        'id': id,
        'username': username,
        'email': email,
        'phone': phone,
        'address': address,
        'location': location,
        'google_maps_directions_url': googleMapsUrl,
        'role': role,
        'is_approved': isApproved,
        'spare_alert_lead_days': spareAlertLeadDays,
        'logo': logoUrl,
      };
}

class WarrantyItem {
  final int id;
  final String name;
  final String startDate;
  final String endDate;
  final String periodLabel;
  final bool isActive;
  final String statusLabel;

  const WarrantyItem({
    required this.id,
    required this.name,
    required this.startDate,
    required this.endDate,
    required this.periodLabel,
    required this.isActive,
    required this.statusLabel,
  });

  factory WarrantyItem.fromJson(Map<String, dynamic> json) {
    return WarrantyItem(
      id: _asInt(json['id']),
      name: _asStr(json['name']),
      startDate: _asStr(json['warranty_start_date']),
      endDate: _asStr(json['warranty_end_date']),
      periodLabel: _asStr(json['warranty_period_label']),
      isActive: json['is_warranty_active'] == true,
      statusLabel: _asStr(json['warranty_status_label']),
    );
  }
}

class AssignedProduct {
  final int id;
  final String displayName;
  final String assignmentName;
  final String description;
  final String imageUrl;
  final String installationLabel;
  final String installationAddress;
  final String serialNumber;
  final String assignedDate;
  final bool hasWarranty;
  final bool isWarrantyActive;
  final String warrantyEndDate;
  final String warrantyPeriodLabel;
  final String warrantyStatusLabel;
  final String warrantyComponentSummary;
  final List<WarrantyItem> warrantyItems;

  const AssignedProduct({
    required this.id,
    required this.displayName,
    required this.assignmentName,
    required this.description,
    required this.imageUrl,
    required this.installationLabel,
    required this.installationAddress,
    required this.serialNumber,
    required this.assignedDate,
    required this.hasWarranty,
    required this.isWarrantyActive,
    required this.warrantyEndDate,
    required this.warrantyPeriodLabel,
    required this.warrantyStatusLabel,
    required this.warrantyComponentSummary,
    required this.warrantyItems,
  });

  factory AssignedProduct.fromJson(Map<String, dynamic> json) {
    final productObj = (json['product'] as Map<String, dynamic>?) ?? const {};
    final variantObj = (json['variant'] as Map<String, dynamic>?) ?? const {};
    final variantImage = _asStr(variantObj['image']);
    final productImage = _asStr(productObj['image']);
    final rawItems = (json['warranty_items'] as List?) ?? const [];

    return AssignedProduct(
      id: _asInt(json['id']),
      displayName: _asStr(
        json['product_display_name'],
        fallback: _asStr(productObj['name'], fallback: 'Water Purifier'),
      ),
      assignmentName: _asStr(
        json['assignment_display_name'],
        fallback: _asStr(json['product_display_name'], fallback: 'Water Purifier'),
      ),
      description: _asStr(productObj['description']),
      imageUrl: variantImage.isNotEmpty ? variantImage : productImage,
      installationLabel: _asStr(json['installation_label']),
      installationAddress: _asStr(json['installation_address']),
      serialNumber: _asStr(json['serial_number']),
      assignedDate: _asStr(json['assigned_date']),
      hasWarranty: json['has_warranty'] == true,
      isWarrantyActive: json['is_warranty_active'] == true,
      warrantyEndDate: _asStr(json['warranty_end_date']),
      warrantyPeriodLabel: _asStr(json['warranty_period_label']),
      warrantyStatusLabel: _asStr(json['warranty_status_label']),
      warrantyComponentSummary: _asStr(json['warranty_component_summary']),
      warrantyItems: rawItems
          .whereType<Map<String, dynamic>>()
          .map(WarrantyItem.fromJson)
          .toList(),
    );
  }
}

class SpareAlert {
  final int clientProductId;
  final int spareId;
  final String productName;
  final String spareName;
  final String duration;
  final int durationDays;
  final String dueDate;
  final int daysLeft;
  final String status;
  final String clientResponse;
  final String responseNote;

  const SpareAlert({
    required this.clientProductId,
    required this.spareId,
    required this.productName,
    required this.spareName,
    required this.duration,
    required this.durationDays,
    required this.dueDate,
    required this.daysLeft,
    required this.status,
    required this.clientResponse,
    required this.responseNote,
  });

  factory SpareAlert.fromJson(Map<String, dynamic> json) {
    return SpareAlert(
      clientProductId: _asInt(json['client_product_id']),
      spareId: _asInt(json['spare_id']),
      productName: _asStr(json['product_name']),
      spareName: _asStr(json['spare_name']),
      duration: _asStr(json['duration']),
      durationDays: _asInt(json['duration_days']),
      dueDate: _asStr(json['due_date']),
      daysLeft: _asInt(json['days_left']),
      status: _asStr(json['status'], fallback: 'due_soon'),
      clientResponse: _asStr(json['client_response']),
      responseNote: _asStr(json['response_note']),
    );
  }
}

class SpareHistoryItem {
  final int id;
  final String action;
  final String actorUsername;
  final String previousDueDate;
  final String newDueDate;
  final int previousDurationDays;
  final int newDurationDays;
  final String note;
  final String createdAt;

  const SpareHistoryItem({
    required this.id,
    required this.action,
    required this.actorUsername,
    required this.previousDueDate,
    required this.newDueDate,
    required this.previousDurationDays,
    required this.newDurationDays,
    required this.note,
    required this.createdAt,
  });

  String get actionLabel {
    switch (action) {
      case 'accepted':
        return 'Replaced';
      case 'denied':
        return 'Denied';
      case 'schedule_updated':
        return 'Schedule Updated';
      case 'pending':
        return 'Requested';
      default:
        return action.isEmpty ? 'Update' : action;
    }
  }

  factory SpareHistoryItem.fromJson(Map<String, dynamic> json) {
    return SpareHistoryItem(
      id: _asInt(json['id']),
      action: _asStr(json['action']),
      actorUsername: _asStr(json['actor_username']),
      previousDueDate: _asStr(json['previous_due_date']),
      newDueDate: _asStr(json['new_due_date']),
      previousDurationDays: _asInt(json['previous_duration_days']),
      newDurationDays: _asInt(json['new_duration_days']),
      note: _asStr(json['note']),
      createdAt: _asStr(json['created_at']),
    );
  }
}

class SpareTimelineItem {
  final int spareId;
  final String spareName;
  final String duration;
  final int durationDays;
  final String dueDate;
  final int daysLeft;
  final String status;
  final String clientResponse;
  final String responseNote;
  final List<SpareHistoryItem> history;

  const SpareTimelineItem({
    required this.spareId,
    required this.spareName,
    required this.duration,
    required this.durationDays,
    required this.dueDate,
    required this.daysLeft,
    required this.status,
    required this.clientResponse,
    required this.responseNote,
    this.history = const [],
  });

  factory SpareTimelineItem.fromJson(Map<String, dynamic> json) {
    final actualDays = json.containsKey('actual_days_left')
        ? _asInt(json['actual_days_left'])
        : _asInt(json['days_left']);
    final rawStatus = _asStr(json['status']);
    final resolvedStatus = rawStatus.isNotEmpty
        ? rawStatus
        : (json['needs_change'] == true
            ? (actualDays < 0 ? 'overdue' : 'due_today')
            : (json['due_soon'] == true ? 'due_soon' : 'healthy'));
    final rawHistory = (json['history'] as List?) ?? const [];
    final parsedHistory = rawHistory
        .whereType<Map>()
        .map((e) => SpareHistoryItem.fromJson(Map<String, dynamic>.from(e)))
        .toList();

    return SpareTimelineItem(
      spareId: _asInt(json['spare_id'], fallback: _asInt(json['id'])),
      spareName: _asStr(json['spare_name'], fallback: _asStr(json['name'])),
      duration: _asStr(json['duration']),
      durationDays: _asInt(json['duration_days']),
      dueDate: _asStr(
        json['due_date'],
        fallback: _asStr(json['next_change'], fallback: _asStr(json['next_due_date'])),
      ),
      daysLeft: actualDays,
      status: resolvedStatus,
      clientResponse: _asStr(json['client_response']),
      responseNote: _asStr(json['response_note']),
      history: parsedHistory,
    );
  }
}

class AppNotification {
  final int id;
  final String title;
  final String message;
  final String notificationType;
  final bool isRead;
  final String createdAt;
  final String redirectUrl;

  const AppNotification({
    required this.id,
    required this.title,
    required this.message,
    required this.notificationType,
    required this.isRead,
    required this.createdAt,
    required this.redirectUrl,
  });

  factory AppNotification.fromJson(Map<String, dynamic> json) {
    return AppNotification(
      id: _asInt(json['id']),
      title: _asStr(json['title'], fallback: 'Pure H2O Alert'),
      message: _asStr(json['message']),
      notificationType: _asStr(json['notification_type'], fallback: 'info'),
      isRead: json['is_read'] == true,
      createdAt: _asStr(json['created_at']),
      redirectUrl: _asStr(json['redirect_url']),
    );
  }

  AppNotification copyWith({bool? isRead}) => AppNotification(
        id: id,
        title: title,
        message: message,
        notificationType: notificationType,
        isRead: isRead ?? this.isRead,
        createdAt: createdAt,
        redirectUrl: redirectUrl,
      );
}

class SupportContact {
  final String companyName;
  final String supportPhone;
  final String supportEmail;
  final String whatsappPhone;

  const SupportContact({
    required this.companyName,
    required this.supportPhone,
    required this.supportEmail,
    required this.whatsappPhone,
  });

  factory SupportContact.fromJson(Map<String, dynamic> json) {
    final phone = _asStr(json['support_phone'], fallback: '+919087495253');
    return SupportContact(
      companyName: _asStr(json['company_name'], fallback: 'Pure H2O'),
      supportPhone: phone,
      supportEmail: _asStr(json['support_email'], fallback: 'pureh2opattambi@gmail.com'),
      whatsappPhone: _asStr(json['whatsapp_number'], fallback: phone),
    );
  }

  static const SupportContact fallback = SupportContact(
    companyName: 'Pure H2O',
    supportPhone: '+919087495253',
    supportEmail: 'pureh2opattambi@gmail.com',
    whatsappPhone: '919087495253',
  );
}

int _asInt(dynamic v, {int fallback = 0}) {
  if (v is int) return v;
  if (v is num) return v.toInt();
  return int.tryParse(v?.toString() ?? '') ?? fallback;
}

String _asStr(dynamic v, {String fallback = ''}) {
  final s = v?.toString().trim() ?? '';
  return s.isEmpty || s == 'null' ? fallback : s;
}

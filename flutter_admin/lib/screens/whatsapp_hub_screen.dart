import 'dart:convert';
import 'dart:typed_data';

import 'package:flutter/material.dart';
import 'package:provider/provider.dart';

import '../core/app_theme.dart';
import '../models/admin_models.dart';
import '../providers/admin_state.dart';
import '../widgets/app_error_notice.dart';

class WhatsAppHubScreen extends StatefulWidget {
  const WhatsAppHubScreen({super.key});

  @override
  State<WhatsAppHubScreen> createState() => _WhatsAppHubScreenState();
}

class _WhatsAppHubScreenState extends State<WhatsAppHubScreen>
    with SingleTickerProviderStateMixin {
  late final TabController _tabs;
  WhatsAppStatusData? _status;
  SupportSettingsModel? _settings;
  List<WhatsAppChatItem> _chats = const [];
  bool _loadingStatus = true;
  bool _loadingChats = true;
  Object? _error;

  final _testPhoneCtrl = TextEditingController();
  final _testMsgCtrl = TextEditingController(
    text: 'Pure H2O WhatsApp test message. Connection verified.',
  );

  bool _waEnabled = true;
  bool _waAssign = true;
  bool _waReminder = true;
  bool _waReplaced = true;
  final _leadCtrl = TextEditingController(text: '7');
  final _delayCtrl = TextEditingController(text: '6');

  @override
  void initState() {
    super.initState();
    _tabs = TabController(length: 3, vsync: this);
    _loadAll();
  }

  @override
  void dispose() {
    _tabs.dispose();
    _testPhoneCtrl.dispose();
    _testMsgCtrl.dispose();
    _leadCtrl.dispose();
    _delayCtrl.dispose();
    super.dispose();
  }

  Future<void> _loadAll() async {
    await Future.wait([_loadStatus(), _loadChats(), _loadSettings()]);
  }

  Future<void> _loadStatus() async {
    setState(() {
      _loadingStatus = true;
      _error = null;
    });
    try {
      final st = await context.read<AdminState>().api.fetchWhatsAppStatus();
      if (mounted) setState(() => _status = st);
    } catch (e) {
      if (mounted) setState(() => _error = e);
    } finally {
      if (mounted) setState(() => _loadingStatus = false);
    }
  }

  Future<void> _loadChats() async {
    setState(() => _loadingChats = true);
    try {
      final list = await context.read<AdminState>().api.fetchWhatsAppChats();
      if (mounted) setState(() => _chats = list);
    } catch (_) {
      // Bridge might be temporarily offline; status card shows exact connectivity.
    } finally {
      if (mounted) setState(() => _loadingChats = false);
    }
  }

  Future<void> _loadSettings() async {
    try {
      final s = await context.read<AdminState>().api.fetchSupportSettings();
      if (!mounted) return;
      setState(() {
        _settings = s;
        _waEnabled = s.whatsappMessagesEnabled;
        _waAssign = s.whatsappAssignmentMessagesEnabled;
        _waReminder = s.whatsappSpareReminderMessagesEnabled;
        _waReplaced = s.whatsappReplacementMessagesEnabled;
        _leadCtrl.text = '${s.whatsappReminderLeadDays}';
        _delayCtrl.text = '${s.whatsappMessageDelaySeconds}';
      });
    } catch (_) {}
  }

  Future<void> _runBridgeAction(String action, {Map<String, dynamic>? payload}) async {
    try {
      final res = await context.read<AdminState>().api.postWhatsAppAction(action, payload: payload);
      if (mounted) {
        final msg = (res['message'] ?? 'Action "$action" sent.').toString();
        showAppSuccessSnackBar(context, msg);
        _loadStatus();
      }
    } catch (e) {
      if (mounted) showAppErrorSnackBar(context, e);
    }
  }

  Uint8List? _decodeQr(String dataUrl) {
    final trimmed = dataUrl.trim();
    if (trimmed.isEmpty) return null;
    try {
      final base64Part = trimmed.contains(',') ? trimmed.split(',').last : trimmed;
      return base64Decode(base64Part);
    } catch (_) {
      return null;
    }
  }

  @override
  Widget build(BuildContext context) {
    return Scaffold(
      appBar: AppBar(
        title: const Text('WhatsApp Hub'),
        actions: [
          IconButton(icon: const Icon(Icons.refresh_rounded), onPressed: _loadAll),
        ],
        bottom: TabBar(
          controller: _tabs,
          tabs: const [
            Tab(text: 'Connection'),
            Tab(text: 'Live Chats'),
            Tab(text: 'Automation'),
          ],
        ),
      ),
      body: TabBarView(
        controller: _tabs,
        children: [
          _buildConnectionTab(),
          _buildChatsTab(),
          _buildAutomationTab(),
        ],
      ),
    );
  }

  Widget _buildConnectionTab() {
    final st = _status;
    final qrBytes = st != null ? _decodeQr(st.qrCodeDataUrl) : null;

    return RefreshIndicator(
      onRefresh: _loadStatus,
      child: ListView(
        padding: const EdgeInsets.all(14),
        children: [
          if (_error != null) ...[
            AppErrorNotice(error: _error!),
            const SizedBox(height: 12),
          ],
          if (_loadingStatus && st == null)
            const Center(child: Padding(padding: EdgeInsets.all(32), child: CircularProgressIndicator()))
          else if (st != null) ...[
            Card(
              child: Padding(
                padding: const EdgeInsets.all(16),
                child: Column(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: [
                    Row(
                      children: [
                        CircleAvatar(
                          backgroundColor: (st.isConnected ? AppTheme.success : AppTheme.warning)
                              .withValues(alpha: 0.14),
                          child: Icon(
                            st.isConnected ? Icons.check_circle_outline : Icons.qr_code_2_rounded,
                            color: st.isConnected ? AppTheme.success : AppTheme.warning,
                          ),
                        ),
                        const SizedBox(width: 12),
                        Expanded(
                          child: Column(
                            crossAxisAlignment: CrossAxisAlignment.start,
                            children: [
                              Text(
                                st.isConnected ? 'WhatsApp Connected' : 'Status: ${st.status.toUpperCase()}',
                                style: const TextStyle(fontWeight: FontWeight.w800, fontSize: 16),
                              ),
                              if (st.pushName.isNotEmpty || st.phone.isNotEmpty)
                                Text(
                                  [st.pushName, st.phone].where((e) => e.isNotEmpty).join(' · '),
                                  style: const TextStyle(color: AppTheme.muted, fontSize: 13),
                                ),
                            ],
                          ),
                        ),
                      ],
                    ),
                    if (st.errorMessage.isNotEmpty) ...[
                      const SizedBox(height: 10),
                      Text(st.errorMessage, style: const TextStyle(color: AppTheme.danger, fontSize: 12.5)),
                    ],
                    if (qrBytes != null) ...[
                      const SizedBox(height: 14),
                      const Text(
                        'Scan QR in WhatsApp Linked Devices:',
                        style: TextStyle(fontWeight: FontWeight.w700),
                      ),
                      const SizedBox(height: 8),
                      Center(
                        child: ClipRRect(
                          borderRadius: BorderRadius.circular(14),
                          child: Image.memory(qrBytes, width: 220, height: 220, fit: BoxFit.contain),
                        ),
                      ),
                    ],
                    const SizedBox(height: 14),
                    Wrap(
                      spacing: 8,
                      runSpacing: 8,
                      children: [
                        ElevatedButton.icon(
                          onPressed: _loadStatus,
                          icon: const Icon(Icons.refresh_rounded, size: 17),
                          label: const Text('Check Status'),
                        ),
                        OutlinedButton.icon(
                          onPressed: () => _runBridgeAction('restart'),
                          icon: const Icon(Icons.restart_alt_rounded, size: 17),
                          label: const Text('Restart Bridge'),
                        ),
                        OutlinedButton.icon(
                          style: OutlinedButton.styleFrom(foregroundColor: AppTheme.danger),
                          onPressed: () => _runBridgeAction('logout'),
                          icon: const Icon(Icons.link_off_rounded, size: 17),
                          label: const Text('Log Out Session'),
                        ),
                      ],
                    ),
                  ],
                ),
              ),
            ),
            const SizedBox(height: 14),
          ],
          Card(
            child: Padding(
              padding: const EdgeInsets.all(16),
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.stretch,
                children: [
                  const Text('Send Test Message', style: TextStyle(fontWeight: FontWeight.w800, fontSize: 15.5)),
                  const SizedBox(height: 10),
                  TextField(
                    controller: _testPhoneCtrl,
                    keyboardType: TextInputType.phone,
                    decoration: const InputDecoration(
                      labelText: 'Recipient WhatsApp Number',
                      hintText: '+919876543210',
                    ),
                  ),
                  const SizedBox(height: 10),
                  TextField(
                    controller: _testMsgCtrl,
                    maxLines: 2,
                    decoration: const InputDecoration(labelText: 'Test Message Text'),
                  ),
                  const SizedBox(height: 12),
                  ElevatedButton.icon(
                    onPressed: () {
                      final phone = _testPhoneCtrl.text.trim();
                      if (phone.isEmpty) {
                        showAppErrorSnackBar(context, 'Enter recipient phone number.');
                        return;
                      }
                      _runBridgeAction('send_test', payload: {
                        'recipient_phone': phone,
                        'message_text': _testMsgCtrl.text.trim(),
                      });
                    },
                    icon: const Icon(Icons.send_rounded, size: 17),
                    label: const Text('Send Test Message'),
                  ),
                ],
              ),
            ),
          ),
        ],
      ),
    );
  }

  Widget _buildChatsTab() {
    if (_loadingChats && _chats.isEmpty) {
      return const Center(child: CircularProgressIndicator());
    }
    return RefreshIndicator(
      onRefresh: _loadChats,
      child: _chats.isEmpty
          ? ListView(
              children: const [
                SizedBox(height: 100),
                Icon(Icons.chat_bubble_outline_rounded, size: 54, color: AppTheme.muted),
                SizedBox(height: 10),
                Center(
                  child: Text(
                    'No WhatsApp chats loaded.\nConnect the bridge and pull to refresh.',
                    textAlign: TextAlign.center,
                    style: TextStyle(color: AppTheme.muted),
                  ),
                ),
              ],
            )
          : ListView.builder(
              padding: const EdgeInsets.all(12),
              itemCount: _chats.length,
              itemBuilder: (_, idx) {
                final c = _chats[idx];
                return Card(
                  margin: const EdgeInsets.only(bottom: 8),
                  child: ListTile(
                    leading: CircleAvatar(
                      backgroundColor: const Color(0xFFDCFCE7),
                      child: Text(
                        c.name.isNotEmpty ? c.name[0].toUpperCase() : 'W',
                        style: const TextStyle(color: Color(0xFF15803D), fontWeight: FontWeight.w800),
                      ),
                    ),
                    title: Text(c.name, style: const TextStyle(fontWeight: FontWeight.w800)),
                    subtitle: Text(
                      c.lastMessage.isNotEmpty ? c.lastMessage : c.phone,
                      maxLines: 1,
                      overflow: TextOverflow.ellipsis,
                    ),
                    trailing: Column(
                      mainAxisAlignment: MainAxisAlignment.center,
                      crossAxisAlignment: CrossAxisAlignment.end,
                      children: [
                        if (c.timestampLabel.isNotEmpty)
                          Text(c.timestampLabel, style: const TextStyle(fontSize: 11, color: AppTheme.muted)),
                        if (c.unreadCount > 0)
                          Container(
                            margin: const EdgeInsets.only(top: 4),
                            padding: const EdgeInsets.symmetric(horizontal: 6, vertical: 2),
                            decoration: BoxDecoration(
                              color: const Color(0xFF15803D),
                              borderRadius: BorderRadius.circular(999),
                            ),
                            child: Text(
                              '${c.unreadCount}',
                              style: const TextStyle(color: Colors.white, fontSize: 10.5, fontWeight: FontWeight.w800),
                            ),
                          ),
                      ],
                    ),
                    onTap: () => Navigator.push(
                      context,
                      MaterialPageRoute(builder: (_) => _WhatsAppChatThreadScreen(chat: c)),
                    ),
                  ),
                );
              },
            ),
    );
  }

  Widget _buildAutomationTab() {
    return ListView(
      padding: const EdgeInsets.all(14),
      children: [
        Card(
          child: Padding(
            padding: const EdgeInsets.all(16),
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.stretch,
              children: [
                const Text('WhatsApp Automation Rules', style: TextStyle(fontSize: 16, fontWeight: FontWeight.w800)),
                const SizedBox(height: 8),
                SwitchListTile.adaptive(
                  contentPadding: EdgeInsets.zero,
                  value: _waEnabled,
                  title: const Text('Master WhatsApp Messaging'),
                  onChanged: (v) => setState(() => _waEnabled = v),
                ),
                SwitchListTile.adaptive(
                  contentPadding: EdgeInsets.zero,
                  value: _waAssign,
                  title: const Text('Send Welcome on Purifier Assign'),
                  onChanged: _waEnabled ? (v) => setState(() => _waAssign = v) : null,
                ),
                SwitchListTile.adaptive(
                  contentPadding: EdgeInsets.zero,
                  value: _waReminder,
                  title: const Text('Send Upcoming Spare Reminders'),
                  onChanged: _waEnabled ? (v) => setState(() => _waReminder = v) : null,
                ),
                SwitchListTile.adaptive(
                  contentPadding: EdgeInsets.zero,
                  value: _waReplaced,
                  title: const Text('Send Filter Replaced Receipts'),
                  onChanged: _waEnabled ? (v) => setState(() => _waReplaced = v) : null,
                ),
                const SizedBox(height: 8),
                Row(
                  children: [
                    Expanded(
                      child: TextField(
                        controller: _leadCtrl,
                        keyboardType: TextInputType.number,
                        decoration: const InputDecoration(labelText: 'Reminder Lead Days'),
                      ),
                    ),
                    const SizedBox(width: 10),
                    Expanded(
                      child: TextField(
                        controller: _delayCtrl,
                        keyboardType: TextInputType.number,
                        decoration: const InputDecoration(labelText: 'Base Delay (sec)'),
                      ),
                    ),
                  ],
                ),
                const SizedBox(height: 14),
                ElevatedButton(
                  onPressed: () async {
                    try {
                      final state = context.read<AdminState>();
                      await state.api.updateSupportSettings({
                        if (_settings != null) 'company_name': _settings!.companyName,
                        'whatsapp_messages_enabled': _waEnabled,
                        'whatsapp_assignment_messages_enabled': _waAssign,
                        'whatsapp_spare_reminder_messages_enabled': _waReminder,
                        'whatsapp_replacement_messages_enabled': _waReplaced,
                        'whatsapp_reminder_lead_days': (int.tryParse(_leadCtrl.text.trim()) ?? 7).clamp(1, 60),
                        'whatsapp_message_delay_seconds': (int.tryParse(_delayCtrl.text.trim()) ?? 6).clamp(1, 60),
                      });
                      if (mounted) showAppSuccessSnackBar(context, 'WhatsApp automation updated.');
                    } catch (e) {
                      if (mounted) showAppErrorSnackBar(context, e);
                    }
                  },
                  child: const Text('Save Automation Settings'),
                ),
              ],
            ),
          ),
        ),
      ],
    );
  }
}

class _WhatsAppChatThreadScreen extends StatefulWidget {
  final WhatsAppChatItem chat;

  const _WhatsAppChatThreadScreen({required this.chat});

  @override
  State<_WhatsAppChatThreadScreen> createState() => _WhatsAppChatThreadScreenState();
}

class _WhatsAppChatThreadScreenState extends State<_WhatsAppChatThreadScreen> {
  List<WhatsAppChatMessage> _messages = const [];
  final _replyCtrl = TextEditingController();
  bool _loading = true;
  bool _sending = false;
  Object? _error;

  @override
  void initState() {
    super.initState();
    _load();
  }

  @override
  void dispose() {
    _replyCtrl.dispose();
    super.dispose();
  }

  Future<void> _load() async {
    setState(() {
      _loading = true;
      _error = null;
    });
    try {
      final list = await context.read<AdminState>().api.fetchWhatsAppChatMessages(widget.chat.id);
      if (mounted) setState(() => _messages = list);
    } catch (e) {
      if (mounted) setState(() => _error = e);
    } finally {
      if (mounted) setState(() => _loading = false);
    }
  }

  Future<void> _send() async {
    final text = _replyCtrl.text.trim();
    if (text.isEmpty || _sending) return;
    setState(() => _sending = true);
    try {
      await context.read<AdminState>().api.sendWhatsAppChatMessage(widget.chat.id, text);
      _replyCtrl.clear();
      await _load();
    } catch (e) {
      if (mounted) showAppErrorSnackBar(context, e);
    } finally {
      if (mounted) setState(() => _sending = false);
    }
  }

  @override
  Widget build(BuildContext context) {
    return Scaffold(
      appBar: AppBar(
        title: Text(widget.chat.name),
        actions: [
          IconButton(icon: const Icon(Icons.refresh_rounded), onPressed: _load),
        ],
      ),
      body: Column(
        children: [
          if (_error != null)
            Padding(padding: const EdgeInsets.all(12), child: AppErrorNotice(error: _error!)),
          Expanded(
            child: _loading && _messages.isEmpty
                ? const Center(child: CircularProgressIndicator())
                : ListView.builder(
                    padding: const EdgeInsets.all(14),
                    itemCount: _messages.length,
                    itemBuilder: (_, idx) {
                      final m = _messages[idx];
                      return Align(
                        alignment: m.fromMe ? Alignment.centerRight : Alignment.centerLeft,
                        child: Container(
                          constraints: const BoxConstraints(maxWidth: 290),
                          margin: const EdgeInsets.only(bottom: 8),
                          padding: const EdgeInsets.symmetric(horizontal: 12, vertical: 9),
                          decoration: BoxDecoration(
                            color: m.fromMe ? AppTheme.oceanPrimary : Colors.white,
                            borderRadius: BorderRadius.circular(14),
                            border: m.fromMe ? null : Border.all(color: AppTheme.border),
                          ),
                          child: Column(
                            crossAxisAlignment: CrossAxisAlignment.end,
                            children: [
                              Text(
                                m.body,
                                style: TextStyle(
                                  color: m.fromMe ? Colors.white : AppTheme.ink,
                                  fontSize: 13.5,
                                ),
                              ),
                              if (m.timestampLabel.isNotEmpty) ...[
                                const SizedBox(height: 3),
                                Text(
                                  m.timestampLabel,
                                  style: TextStyle(
                                    color: m.fromMe ? Colors.white70 : AppTheme.muted,
                                    fontSize: 10,
                                  ),
                                ),
                              ],
                            ],
                          ),
                        ),
                      );
                    },
                  ),
          ),
          SafeArea(
            top: false,
            child: Padding(
              padding: const EdgeInsets.fromLTRB(12, 6, 12, 10),
              child: Row(
                children: [
                  Expanded(
                    child: TextField(
                      controller: _replyCtrl,
                      decoration: const InputDecoration(
                        hintText: 'Write WhatsApp reply...',
                        contentPadding: EdgeInsets.symmetric(horizontal: 14, vertical: 10),
                      ),
                    ),
                  ),
                  const SizedBox(width: 8),
                  IconButton.filled(
                    onPressed: _sending ? null : _send,
                    icon: _sending
                        ? const SizedBox(
                            width: 18,
                            height: 18,
                            child: CircularProgressIndicator(strokeWidth: 2, color: Colors.white),
                          )
                        : const Icon(Icons.send_rounded),
                  ),
                ],
              ),
            ),
          ),
        ],
      ),
    );
  }
}

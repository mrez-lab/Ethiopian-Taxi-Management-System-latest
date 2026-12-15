import 'dart:async';
import 'package:flutter/material.dart';
import 'package:flutter_map/flutter_map.dart';
import 'package:latlong2/latlong.dart';
import 'l10n/strings.dart';
import 'services/api_client.dart';
import 'services/ws_tracking_service.dart';

const Color kShrubGreen = Color(0xFF073737);
const Color kMattWhite = Color(0xFFFDFFD4);

void main() {
  runApp(const EttmsApp());
}

class EttmsApp extends StatefulWidget {
  const EttmsApp({super.key});

  @override
  State<EttmsApp> createState() => _EttmsAppState();
}

class _EttmsAppState extends State<EttmsApp> {
  final EttmsApiClient _api = EttmsApiClient();
  String _lang = 'en';
  bool _ready = false;

  @override
  void initState() {
    super.initState();
    _api.loadToken().then((_) {
      if (mounted) setState(() => _ready = true);
    });
  }

  @override
  Widget build(BuildContext context) {
    final strings = AppStrings(_lang);
    return MaterialApp(
      title: strings.appTitle,
      debugShowCheckedModeBanner: false,
      theme: ThemeData(
        scaffoldBackgroundColor: kMattWhite,
        colorScheme: ColorScheme.fromSeed(
          seedColor: kShrubGreen,
          primary: kShrubGreen,
          surface: kMattWhite,
        ),
        appBarTheme: const AppBarTheme(
          backgroundColor: kShrubGreen,
          foregroundColor: kMattWhite,
        ),
        useMaterial3: true,
      ),
      home: !_ready
          ? const Scaffold(body: Center(child: CircularProgressIndicator()))
          : (_api.token != null && _api.token!.isNotEmpty)
              ? BookingScreen(
                  api: _api,
                  strings: strings,
                  onSelectLang: (lang) => setState(() => _lang = lang),
                  onLogout: () async {
                    await _api.logout();
                    if (mounted) setState(() {});
                  },
                )
              : AuthScreen(
                  api: _api,
                  strings: strings,
                  onSelectLang: (lang) => setState(() => _lang = lang),
                  onAuthenticated: () => setState(() {}),
                ),
    );
  }
}

Widget _langDropdown(String currentLang, ValueChanged<String> onChanged) {
  return DropdownButtonHideUnderline(
    child: DropdownButton<String>(
      value: currentLang,
      dropdownColor: kShrubGreen,
      iconEnabledColor: kMattWhite,
      style: const TextStyle(color: kMattWhite, fontWeight: FontWeight.w600),
      items: const [
        DropdownMenuItem(value: 'en', child: Text('🌐 EN')),
        DropdownMenuItem(value: 'am', child: Text('🌐 አማ')),
      ],
      onChanged: (v) {
        if (v != null) onChanged(v);
      },
    ),
  );
}

class AuthScreen extends StatefulWidget {
  final EttmsApiClient api;
  final AppStrings strings;
  final ValueChanged<String> onSelectLang;
  final VoidCallback onAuthenticated;

  const AuthScreen({
    super.key,
    required this.api,
    required this.strings,
    required this.onSelectLang,
    required this.onAuthenticated,
  });

  @override
  State<AuthScreen> createState() => _AuthScreenState();
}

class _AuthScreenState extends State<AuthScreen> {
  bool _isRegister = false;
  bool _loading = false;
  String? _error;
  final _emailCtrl = TextEditingController();
  final _passCtrl = TextEditingController();
  final _nameCtrl = TextEditingController();
  final _phoneCtrl = TextEditingController();

  Future<void> _submit() async {
    setState(() {
      _loading = true;
      _error = null;
    });
    try {
      if (_isRegister) {
        await widget.api.register(
          email: _emailCtrl.text.trim(),
          fullName: _nameCtrl.text.trim(),
          phoneNumber: _phoneCtrl.text.trim(),
          password: _passCtrl.text,
          preferredLanguage: widget.strings.lang,
        );
      } else {
        await widget.api.login(_emailCtrl.text.trim(), _passCtrl.text);
      }
      if (!mounted) return;
      widget.onAuthenticated();
    } catch (e) {
      if (mounted) setState(() => _error = e.toString());
    } finally {
      if (mounted) setState(() => _loading = false);
    }
  }

  @override
  void dispose() {
    _emailCtrl.dispose();
    _passCtrl.dispose();
    _nameCtrl.dispose();
    _phoneCtrl.dispose();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) {
    final s = widget.strings;
    return Scaffold(
      appBar: AppBar(
        title: Text(s.appTitle),
        actions: [
          Padding(
            padding: const EdgeInsets.only(right: 12),
            child: _langDropdown(s.lang, widget.onSelectLang),
          ),
        ],
      ),
      body: ListView(
        padding: const EdgeInsets.all(20),
        children: [
          Container(
            padding: const EdgeInsets.all(16),
            decoration: BoxDecoration(
              color: kShrubGreen,
              borderRadius: BorderRadius.circular(14),
            ),
            child: Text(
              s.isAm
                  ? 'እንኳን ወደ የኢትዮጵያ ብሔራዊ ታክሲ በደህና መጡ'
                  : 'Welcome to Ethiopian National Taxi — Safe & Transparent Rides',
              style: const TextStyle(color: kMattWhite, fontSize: 16, fontWeight: FontWeight.w600),
            ),
          ),
          const SizedBox(height: 16),
          SegmentedButton<bool>(
            segments: [
              ButtonSegment(value: false, label: Text(s.signIn)),
              ButtonSegment(value: true, label: Text(s.register)),
            ],
            selected: {_isRegister},
            onSelectionChanged: (v) => setState(() => _isRegister = v.first),
          ),
          const SizedBox(height: 16),
          if (_isRegister) ...[
            TextField(controller: _nameCtrl, decoration: InputDecoration(labelText: s.fullName)),
            const SizedBox(height: 10),
            TextField(controller: _phoneCtrl, decoration: InputDecoration(labelText: s.phone)),
            const SizedBox(height: 10),
          ],
          TextField(controller: _emailCtrl, decoration: InputDecoration(labelText: s.email)),
          const SizedBox(height: 10),
          TextField(controller: _passCtrl, obscureText: true, decoration: InputDecoration(labelText: s.password)),
          const SizedBox(height: 18),
          if (_error != null) Text(_error!, style: const TextStyle(color: Colors.red)),
          FilledButton(
            onPressed: _loading ? null : _submit,
            child: Text(_isRegister ? s.register : s.signIn),
          ),
        ],
      ),
    );
  }
}

class BookingScreen extends StatefulWidget {
  final EttmsApiClient api;
  final AppStrings strings;
  final ValueChanged<String> onSelectLang;
  final VoidCallback onLogout;

  const BookingScreen({
    super.key,
    required this.api,
    required this.strings,
    required this.onSelectLang,
    required this.onLogout,
  });

  @override
  State<BookingScreen> createState() => _BookingScreenState();
}

class _BookingScreenState extends State<BookingScreen> {
  final _pickupCtrl = TextEditingController(text: 'Bole Medhanialem, Addis Ababa');
  final _destCtrl = TextEditingController(text: 'Piassa, Addis Ababa');
  LatLng _pickup = const LatLng(8.995, 38.785);
  LatLng _dest = const LatLng(9.033, 38.750);
  LatLng? _driverPos;
  bool _satellite = false;
  String _serviceType = 'RIDE_HAILING';
  String _vehicleCategory = 'ECONOMY';
  String? _companyId;
  String? _branchId;
  String _status = 'IDLE';
  String? _estimateSummary;
  String? _error;
  Map<String, dynamic>? _activeBooking;
  final WsTrackingService _ws = WsTrackingService();
  StreamSubscription? _wsSub;

  @override
  void initState() {
    super.initState();
    _loadDefaults();
  }

  Future<void> _loadDefaults() async {
    try {
      final comps = await widget.api.listCompanies();
      final brs = await widget.api.listBranches();
      if (!mounted) return;
      String? compId;
      String? branchId;
      if (comps.isNotEmpty) {
        compId = comps.first['id'] as String?;
        for (final b in brs) {
          if (b['company'] == compId) {
            branchId = b['id'] as String?;
            break;
          }
        }
      }
      setState(() {
        _companyId = compId;
        _branchId = branchId;
        _error = (compId == null || branchId == null)
            ? (widget.strings.isAm ? 'ንቁ ኩባንያ ወይም ቅርንጫፍ አልተገኘም።' : 'No active company or branch found.')
            : null;
      });
    } catch (e) {
      if (mounted) setState(() => _error = e.toString());
    }
  }

  Future<void> _estimate() async {
    setState(() => _error = null);
    try {
      final res = await widget.api.estimateRoute(
        pickupLat: _pickup.latitude,
        pickupLon: _pickup.longitude,
        destLat: _dest.latitude,
        destLon: _dest.longitude,
        companyId: _companyId,
        branchId: _branchId,
        vehicleCategory: _vehicleCategory,
      );
      if (!mounted) return;
      setState(() {
        _estimateSummary =
            '${res['distance_km']} km • ${res['duration_minutes']} min • ${res['estimated_fare_etb'] ?? ''} ETB';
      });
    } catch (e) {
      if (mounted) setState(() => _error = e.toString());
    }
  }

  Future<void> _requestRide() async {
    if (_companyId == null || _branchId == null) {
      setState(() => _error = widget.strings.isAm ? 'ኩባንያና ቅርንጫፍ አልተመረጡም።' : 'No active company or branch available.');
      return;
    }
    setState(() => _error = null);
    try {
      var booking = await widget.api.createBooking(
        companyId: _companyId!,
        branchId: _branchId!,
        serviceType: _serviceType,
        vehicleCategory: _vehicleCategory,
        pickupAddress: _pickupCtrl.text,
        destAddress: _destCtrl.text,
        pickupLat: _pickup.latitude,
        pickupLon: _pickup.longitude,
        destLat: _dest.latitude,
        destLon: _dest.longitude,
      );
      if (_serviceType == 'RIDE_HAILING') {
        booking = await widget.api.quoteRideHailing(booking['id'] as String);
      }
      if (!mounted) return;
      setState(() {
        _activeBooking = booking;
        _status = booking['status'] as String;
      });
      _wsSub?.cancel();
      _wsSub = _ws.connectToTrip(bookingId: booking['id'] as String, token: widget.api.token!).listen(
        (msg) {
          if (!mounted) return;
          if (msg['event'] == 'booking_status' && msg['status'] != null) {
            setState(() => _status = msg['status'].toString());
          }
          if (msg['event'] == 'driver_location' && msg['latitude'] != null && msg['longitude'] != null) {
            final lat = double.tryParse(msg['latitude'].toString());
            final lng = double.tryParse(msg['longitude'].toString());
            if (lat != null && lng != null) {
              setState(() => _driverPos = LatLng(lat, lng));
            }
          }
        },
        onError: (err) {
          if (mounted) setState(() => _error = 'Tracking error: $err');
        },
      );
    } catch (e) {
      if (mounted) setState(() => _error = e.toString());
    }
  }

  @override
  void dispose() {
    _wsSub?.cancel();
    _ws.dispose();
    _pickupCtrl.dispose();
    _destCtrl.dispose();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) {
    final s = widget.strings;
    final tileUrl = _satellite
        ? 'https://server.arcgisonline.com/ArcGIS/rest/services/World_Imagery/MapServer/tile/{z}/{y}/{x}'
        : 'https://server.arcgisonline.com/ArcGIS/rest/services/World_Street_Map/MapServer/tile/{z}/{y}/{x}';

    return Scaffold(
      appBar: AppBar(
        title: Text(s.bookTaxi),
        actions: [
          IconButton(
            tooltip: _satellite
                ? (s.isAm ? 'የመንገድ ካርታ' : 'Street Map')
                : (s.isAm ? 'የሳተላይት ካርታ' : 'Satellite Map'),
            onPressed: () => setState(() => _satellite = !_satellite),
            icon: Icon(_satellite ? Icons.map : Icons.satellite_alt),
          ),
          _langDropdown(s.lang, widget.onSelectLang),
          IconButton(onPressed: widget.onLogout, icon: const Icon(Icons.logout)),
        ],
      ),
      body: Column(
        children: [
          SizedBox(
            height: 240,
            child: FlutterMap(
              options: MapOptions(
                initialCenter: const LatLng(9.0108, 38.7613),
                initialZoom: 13,
                onTap: (_, point) => setState(() => _dest = point),
              ),
              children: [
                TileLayer(urlTemplate: tileUrl, userAgentPackageName: 'com.ettms.mobile'),
                if (_satellite)
                  TileLayer(
                    urlTemplate:
                        'https://server.arcgisonline.com/ArcGIS/rest/services/Reference/World_Boundaries_and_Places/MapServer/tile/{z}/{y}/{x}',
                    userAgentPackageName: 'com.ettms.mobile',
                  ),
                MarkerLayer(
                  markers: [
                    Marker(point: _pickup, child: const Icon(Icons.my_location, color: kShrubGreen)),
                    Marker(point: _dest, child: const Icon(Icons.flag, color: Colors.red)),
                    if (_driverPos != null)
                      Marker(point: _driverPos!, child: const Icon(Icons.local_taxi, color: Colors.amber)),
                  ],
                ),
              ],
            ),
          ),
          Expanded(
            child: ListView(
              padding: const EdgeInsets.all(16),
              children: [
                DropdownButtonFormField<String>(
                  initialValue: _serviceType,
                  items: [
                    DropdownMenuItem(value: 'RIDE_HAILING', child: Text(s.isAm ? 'ራይድ-ሄይሊንግ' : 'Ride-Hailing')),
                    DropdownMenuItem(value: 'METER', child: Text(s.isAm ? 'ሜትር ታክሲ' : 'Meter Taxi')),
                    DropdownMenuItem(value: 'CONTRACT', child: Text(s.isAm ? 'ኮንትራት ታክሲ' : 'Contract Taxi')),
                  ],
                  onChanged: (v) => setState(() => _serviceType = v ?? 'RIDE_HAILING'),
                ),
                const SizedBox(height: 8),
                DropdownButtonFormField<String>(
                  initialValue: _vehicleCategory,
                  decoration: InputDecoration(labelText: s.carType),
                  items: [
                    DropdownMenuItem(value: 'ECONOMY', child: Text(s.isAm ? 'ኢኮኖሚ' : 'Economy')),
                    DropdownMenuItem(value: 'COMFORT', child: Text(s.isAm ? 'ኮምፎርት' : 'Comfort')),
                    DropdownMenuItem(value: 'BUSINESS', child: Text(s.isAm ? 'ቢዝነስ' : 'Business')),
                    DropdownMenuItem(value: 'SUV_XL', child: Text(s.isAm ? 'ኤስዩቪ / ትልቅ' : 'SUV / XL')),
                    DropdownMenuItem(value: 'MINIBUS', child: Text(s.isAm ? 'ሚኒባስ' : 'Minibus')),
                    DropdownMenuItem(value: 'EV_GREEN', child: Text(s.isAm ? 'ኤሌክትሪክ (EV)' : 'Electric (EV)')),
                  ],
                  onChanged: (v) => setState(() => _vehicleCategory = v ?? 'ECONOMY'),
                ),
                TextField(controller: _pickupCtrl, decoration: InputDecoration(labelText: s.pickup)),
                TextField(controller: _destCtrl, decoration: InputDecoration(labelText: s.destination)),
                const SizedBox(height: 10),
                if (_error != null) Text(_error!, style: const TextStyle(color: Colors.red)),
                if (_estimateSummary != null) Chip(label: Text(_estimateSummary!)),
                Row(
                  children: [
                    Expanded(child: OutlinedButton(onPressed: _estimate, child: Text(s.estimateRoute))),
                    const SizedBox(width: 8),
                    Expanded(child: FilledButton(onPressed: _requestRide, child: Text(s.requestTaxi))),
                  ],
                ),
                const SizedBox(height: 10),
                Text('${s.liveTracking}: $_status', style: const TextStyle(fontWeight: FontWeight.bold)),
                if (_activeBooking != null) ...[
                  const SizedBox(height: 8),
                  Row(
                    children: [
                      if (_status == 'REQUESTED' || _status == 'QUOTED')
                        Expanded(
                          child: OutlinedButton(
                            onPressed: () async {
                              try {
                                final b = await widget.api.confirmBooking(_activeBooking!['id'] as String);
                                if (!mounted) return;
                                setState(() {
                                  _activeBooking = b;
                                  _status = b['status'] as String;
                                  _error = null;
                                });
                              } catch (e) {
                                if (mounted) setState(() => _error = e.toString());
                              }
                            },
                            child: Text(s.confirmBooking),
                          ),
                        ),
                      if (_status == 'COMPLETED') ...[
                        const SizedBox(width: 8),
                        Expanded(
                          child: FilledButton.tonal(
                            onPressed: () async {
                              try {
                                await widget.api.initiateCashPayment(
                                  bookingId: _activeBooking!['id'] as String,
                                );
                                if (!mounted) return;
                                setState(() => _error = null);
                              } catch (e) {
                                if (mounted) setState(() => _error = e.toString());
                              }
                            },
                            child: Text(s.payCash),
                          ),
                        ),
                      ],
                    ],
                  ),
                ],
              ],
            ),
          ),
        ],
      ),
    );
  }
}

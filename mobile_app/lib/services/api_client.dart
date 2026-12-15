import 'dart:convert';
import 'package:flutter_secure_storage/flutter_secure_storage.dart';
import 'package:http/http.dart' as http;

class EttmsApiClient {
  static const String baseUrl = String.fromEnvironment(
    'ETTMS_BASE_URL',
    defaultValue: 'http://10.0.2.2:8000',
  );

  static const FlutterSecureStorage _storage = FlutterSecureStorage();
  static const String _tokenKey = 'ettms_token';

  String? _token;
  String? get token => _token;

  Future<void> loadToken() async {
    _token = await _storage.read(key: _tokenKey);
  }

  Future<void> saveToken(String token) async {
    _token = token;
    await _storage.write(key: _tokenKey, value: token);
  }

  Future<void> clearToken() async {
    _token = null;
    await _storage.delete(key: _tokenKey);
  }

  Map<String, String> _headers({bool auth = true}) {
    final map = <String, String>{'Content-Type': 'application/json'};
    if (auth && _token != null && _token!.isNotEmpty) {
      map['Authorization'] = 'Token $_token';
    }
    return map;
  }

  static const Duration _timeout = Duration(seconds: 15);

  dynamic _parseResponse(http.Response resp) {
    dynamic data;
    if (resp.body.isNotEmpty) {
      try {
        data = jsonDecode(resp.body);
      } catch (_) {
        data = {'detail': resp.body};
      }
    }
    if (resp.statusCode >= 400) {
      final msg = (data is Map<String, dynamic> && data['detail'] != null)
          ? data['detail'].toString()
          : 'Request failed (HTTP ${resp.statusCode}).';
      throw Exception(msg);
    }
    return data;
  }

  Future<void> logout({bool allDevices = false}) async {
    if (_token != null && _token!.isNotEmpty) {
      try {
        await http
            .post(
              Uri.parse('$baseUrl/api/v1/auth/logout/'),
              headers: _headers(),
              body: jsonEncode({'all_devices': allDevices}),
            )
            .timeout(_timeout);
      } catch (_) {}
    }
    await clearToken();
  }

  Future<Map<String, dynamic>> getMe() async {
    final resp = await http
        .get(Uri.parse('$baseUrl/api/v1/auth/me/'), headers: _headers())
        .timeout(_timeout);
    return _parseResponse(resp) as Map<String, dynamic>;
  }

  Future<Map<String, dynamic>> requestEmailVerification(String email) async {
    final resp = await http
        .post(
          Uri.parse('$baseUrl/api/v1/auth/verify-email/request/'),
          headers: _headers(auth: false),
          body: jsonEncode({'email': email}),
        )
        .timeout(_timeout);
    return _parseResponse(resp) as Map<String, dynamic>;
  }

  Future<Map<String, dynamic>> confirmEmailVerification({
    String? email,
    String? code,
    String? token,
  }) async {
    final resp = await http
        .post(
          Uri.parse('$baseUrl/api/v1/auth/verify-email/confirm/'),
          headers: _headers(auth: false),
          body: jsonEncode({
            if (email != null) 'email': email,
            if (code != null) 'code': code,
            if (token != null) 'token': token,
          }),
        )
        .timeout(_timeout);
    return _parseResponse(resp) as Map<String, dynamic>;
  }

  Future<Map<String, dynamic>> requestPasswordReset(String email) async {
    final resp = await http
        .post(
          Uri.parse('$baseUrl/api/v1/auth/password-reset/request/'),
          headers: _headers(auth: false),
          body: jsonEncode({'email': email}),
        )
        .timeout(_timeout);
    return _parseResponse(resp) as Map<String, dynamic>;
  }

  Future<Map<String, dynamic>> confirmPasswordReset({
    required String newPassword,
    String? email,
    String? code,
    String? token,
  }) async {
    final resp = await http
        .post(
          Uri.parse('$baseUrl/api/v1/auth/password-reset/confirm/'),
          headers: _headers(auth: false),
          body: jsonEncode({
            'new_password': newPassword,
            if (email != null) 'email': email,
            if (code != null) 'code': code,
            if (token != null) 'token': token,
          }),
        )
        .timeout(_timeout);
    return _parseResponse(resp) as Map<String, dynamic>;
  }

  Future<Map<String, dynamic>> googleSignIn({
    required String idToken,
    String? phoneNumber,
    String preferredLanguage = 'am',
  }) async {
    final resp = await http
        .post(
          Uri.parse('$baseUrl/api/v1/auth/google/'),
          headers: _headers(auth: false),
          body: jsonEncode({
            'id_token': idToken,
            if (phoneNumber != null && phoneNumber.isNotEmpty) 'phone_number': phoneNumber,
            'preferred_language': preferredLanguage,
          }),
        )
        .timeout(_timeout);
    final data = _parseResponse(resp) as Map<String, dynamic>;
    await saveToken(data['token'] as String);
    return data;
  }

  Future<List<dynamic>> listSessions() async {
    final resp = await http
        .get(Uri.parse('$baseUrl/api/v1/auth/sessions/'), headers: _headers())
        .timeout(_timeout);
    final data = _parseResponse(resp);
    return data is Map<String, dynamic> ? (data['results'] as List<dynamic>) : (data as List<dynamic>);
  }

  Future<void> revokeSession(String sessionId) async {
    final resp = await http
        .delete(Uri.parse('$baseUrl/api/v1/auth/sessions/$sessionId/'), headers: _headers())
        .timeout(_timeout);
    _parseResponse(resp);
  }

  Future<Map<String, dynamic>> cancelPendingCashPayment(String paymentId, {String reason = ''}) async {
    final resp = await http
        .post(
          Uri.parse('$baseUrl/api/v1/payments/$paymentId/cancel/'),
          headers: _headers(),
          body: jsonEncode({'reason': reason}),
        )
        .timeout(_timeout);
    return _parseResponse(resp) as Map<String, dynamic>;
  }

  Future<Map<String, dynamic>> login(String email, String password) async {
    final resp = await http
        .post(
          Uri.parse('$baseUrl/api/v1/auth/login/'),
          headers: _headers(auth: false),
          body: jsonEncode({'email': email, 'password': password}),
        )
        .timeout(_timeout);
    final data = _parseResponse(resp) as Map<String, dynamic>;
    await saveToken(data['token'] as String);
    return data;
  }

  Future<Map<String, dynamic>> register({
    required String email,
    required String fullName,
    required String phoneNumber,
    required String password,
    String preferredLanguage = 'am',
  }) async {
    final resp = await http
        .post(
          Uri.parse('$baseUrl/api/v1/auth/register/'),
          headers: _headers(auth: false),
          body: jsonEncode({
            'email': email,
            'full_name': fullName,
            'phone_number': phoneNumber,
            'password': password,
            'preferred_language': preferredLanguage,
          }),
        )
        .timeout(_timeout);
    final data = _parseResponse(resp) as Map<String, dynamic>;
    await saveToken(data['token'] as String);
    return data;
  }

  Future<List<dynamic>> listCompanies() async {
    final resp = await http
        .get(Uri.parse('$baseUrl/api/v1/organizations/companies/'), headers: _headers())
        .timeout(_timeout);
    final data = _parseResponse(resp);
    return data is Map<String, dynamic> ? (data['results'] as List<dynamic>) : (data as List<dynamic>);
  }

  Future<List<dynamic>> listBranches() async {
    final resp = await http
        .get(Uri.parse('$baseUrl/api/v1/organizations/branches/'), headers: _headers())
        .timeout(_timeout);
    final data = _parseResponse(resp);
    return data is Map<String, dynamic> ? (data['results'] as List<dynamic>) : (data as List<dynamic>);
  }

  Future<Map<String, dynamic>> estimateRoute({
    required double pickupLat,
    required double pickupLon,
    required double destLat,
    required double destLon,
    String? companyId,
    String? branchId,
    String vehicleCategory = 'ECONOMY',
  }) async {
    final resp = await http
        .post(
          Uri.parse('$baseUrl/api/v1/locations/route-estimate/'),
          headers: _headers(),
          body: jsonEncode({
            'pickup_latitude': pickupLat,
            'pickup_longitude': pickupLon,
            'destination_latitude': destLat,
            'destination_longitude': destLon,
            if (companyId != null) 'company': companyId,
            if (branchId != null) 'branch': branchId,
            'vehicle_category': vehicleCategory,
          }),
        )
        .timeout(_timeout);
    return _parseResponse(resp) as Map<String, dynamic>;
  }

  Future<Map<String, dynamic>> createBooking({
    required String companyId,
    required String branchId,
    required String serviceType,
    String vehicleCategory = 'ECONOMY',
    required String pickupAddress,
    required String destAddress,
    required double pickupLat,
    required double pickupLon,
    required double destLat,
    required double destLon,
  }) async {
    final resp = await http
        .post(
          Uri.parse('$baseUrl/api/v1/bookings/'),
          headers: _headers(),
          body: jsonEncode({
            'company': companyId,
            'branch': branchId,
            'service_type': serviceType,
            'vehicle_category': vehicleCategory,
            'pickup_address': pickupAddress,
            'pickup_latitude': pickupLat.toStringAsFixed(6),
            'pickup_longitude': pickupLon.toStringAsFixed(6),
            'destination_address': destAddress,
            'destination_latitude': destLat.toStringAsFixed(6),
            'destination_longitude': destLon.toStringAsFixed(6),
            'requested_pickup_time': DateTime.now().toUtc().toIso8601String(),
            'passenger_count': 1,
          }),
        )
        .timeout(_timeout);
    return _parseResponse(resp) as Map<String, dynamic>;
  }

  Future<Map<String, dynamic>> quoteRideHailing(String bookingId) async {
    final resp = await http
        .post(
          Uri.parse('$baseUrl/api/v1/bookings/$bookingId/quote-ride-hailing/'),
          headers: _headers(),
          body: jsonEncode({}),
        )
        .timeout(_timeout);
    return _parseResponse(resp) as Map<String, dynamic>;
  }

  Future<Map<String, dynamic>> confirmBooking(String bookingId) async {
    final resp = await http
        .post(
          Uri.parse('$baseUrl/api/v1/bookings/$bookingId/confirm/'),
          headers: _headers(),
          body: jsonEncode({}),
        )
        .timeout(_timeout);
    return _parseResponse(resp) as Map<String, dynamic>;
  }

  Future<Map<String, dynamic>> initiateCashPayment({
    required String bookingId,
  }) async {
    final resp = await http
        .post(
          Uri.parse('$baseUrl/api/v1/payments/initiate/'),
          headers: _headers(),
          body: jsonEncode({
            'booking': bookingId,
            'method': 'CASH',
            'idempotency_key': 'mob-cash-$bookingId',
          }),
        )
        .timeout(_timeout);
    return _parseResponse(resp) as Map<String, dynamic>;
  }

  Future<List<dynamic>> listBookings() async {
    final resp = await http
        .get(Uri.parse('$baseUrl/api/v1/bookings/'), headers: _headers())
        .timeout(_timeout);
    final data = _parseResponse(resp);
    return data is Map<String, dynamic> ? (data['results'] as List<dynamic>) : (data as List<dynamic>);
  }

  Future<List<dynamic>> listPayments() async {
    final resp = await http
        .get(Uri.parse('$baseUrl/api/v1/payments/'), headers: _headers())
        .timeout(_timeout);
    final data = _parseResponse(resp);
    return data is Map<String, dynamic> ? (data['results'] as List<dynamic>) : (data as List<dynamic>);
  }
}

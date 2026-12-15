import 'dart:convert';
import 'package:web_socket_channel/web_socket_channel.dart';
import 'api_client.dart';

class WsTrackingService {
  WebSocketChannel? _channel;

  Stream<Map<String, dynamic>> connectToTrip({
    required String bookingId,
    required String token,
  }) {
    final httpUri = Uri.parse(EttmsApiClient.baseUrl);
    final wsScheme = httpUri.scheme == 'https' ? 'wss' : 'ws';
    final wsUri = Uri(
      scheme: wsScheme,
      host: httpUri.host,
      port: httpUri.hasPort ? httpUri.port : null,
      path: '/ws/trips/$bookingId/',
    );
    _channel = WebSocketChannel.connect(
      wsUri,
      protocols: ['ettms-auth', 'token.$token'],
    );
    return _channel!.stream.map((raw) => jsonDecode(raw as String) as Map<String, dynamic>);
  }

  void dispose() {
    _channel?.sink.close();
  }
}

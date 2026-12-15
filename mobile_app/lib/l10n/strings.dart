/// Bilingual English & Amharic (አማርኛ) UI strings for ETTMS Mobile.
class AppStrings {
  final String lang;
  const AppStrings(this.lang);

  bool get isAm => lang == 'am';

  String get appTitle => isAm ? 'የኢትዮጵያ ብሔራዊ ታክሲ' : 'ETTMS Taxi';
  String get signIn => isAm ? 'ግባ' : 'Sign In';
  String get register => isAm ? 'ተመዝገብ' : 'Register';
  String get email => isAm ? 'ኢሜይል' : 'Email';
  String get fullName => isAm ? 'ሙሉ ስም' : 'Full Name';
  String get phone => isAm ? 'ስልክ (+251...)' : 'Phone (+251...)';
  String get password => isAm ? 'የይለፍ ቃል' : 'Password';
  String get bookTaxi => isAm ? 'ታክሲ ይያዙ' : 'Book a Taxi';
  String get pickup => isAm ? 'መነሻ አድራሻ' : 'Pickup Address';
  String get destination => isAm ? 'መድረሻ አድራሻ' : 'Destination Address';
  String get estimateRoute => isAm ? 'ርቀትና ዋጋ ተምን' : 'Estimate Route & Fare';
  String get requestTaxi => isAm ? 'ታክሲ እዘዝ' : 'Request Taxi';
  String get confirmBooking => isAm ? 'ትዕዛዙን አረጋግጥ' : 'Confirm Booking';
  String get payCash => isAm ? 'በጥሬ ብር ክፈል' : 'Pay Cash (ETB)';
  String get liveTracking => isAm ? 'ቀጥታ የጉዞ ክትትል' : 'Live Trip Tracking';
  String get carType => isAm ? 'የመኪና ዓይነት' : 'Car Type';
  String get logout => isAm ? 'ውጣ' : 'Log Out';
  String get forgotPassword => isAm ? 'የይለፍ ቃል ረስተዋል?' : 'Forgot Password?';
  String get verifyEmail => isAm ? 'ኢሜይል አረጋግጥ' : 'Verify Email';
  String get sendCode => isAm ? 'ኮድ ላክ' : 'Send Code';
  String get otpCode => isAm ? 'ባለ 6 አሃዝ ኮድ' : '6-Digit Code';
  String get newPassword => isAm ? 'አዲስ የይለፍ ቃል' : 'New Password';
  String get resetPassword => isAm ? 'የይለፍ ቃል ቀይር' : 'Reset Password';
  String get emailUnverifiedBanner => isAm
      ? 'እባክዎ የኢሜይል አድራሻዎን ያረጋግጡ።'
      : 'Please verify your email address.';
}

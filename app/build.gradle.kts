plugins {
    id("com.android.application")
}

android {
    namespace = "com.nexora.core"
    compileSdk = 35

    defaultConfig {
        applicationId = "com.nexora.core"
        minSdk = 23
        targetSdk = 35
        versionCode = 2
        versionName = "1.4.0"
    }

    signingConfigs {
        create("release") {
            storeFile = rootProject.file("nexora-release.p12")
            storePassword = System.getenv("ANDROID_KEYSTORE_PASSWORD") ?: ""
            keyAlias = System.getenv("ANDROID_KEY_ALIAS") ?: ""
            keyPassword = System.getenv("ANDROID_KEY_PASSWORD") ?: ""
            storeType = "PKCS12"
        }
    }

    buildTypes {
        getByName("release") {
            signingConfig = signingConfigs.getByName("release")
            isMinifyEnabled = true
        }
    }
}

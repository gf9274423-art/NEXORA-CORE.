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

    buildTypes {
        getByName("release") {
            isMinifyEnabled = true
        }
    }
}

import java.io.File
import java.util.Properties

plugins {
    alias(libs.plugins.android.application)
    alias(libs.plugins.kotlin.android)
    alias(libs.plugins.kotlin.compose)
    alias(libs.plugins.kotlin.serialization)
    alias(libs.plugins.roborazzi)
    alias(libs.plugins.kover)
    alias(libs.plugins.google.services)
    alias(libs.plugins.sentry.gradle)
}

roborazzi { outputDir.set(file("src/test/screenshots")) }

// plan NF11: the domain and data code (core/) stays at least 80% covered by tests
kover {
    reports {
        filters { includes { packages("in.carcid.vayu.core") } }
        verify { rule { minBound(80) } }
    }
}

android {
    namespace = "in.carcid.vayu"
    compileSdk = 36

    defaultConfig {
        // one processor type only (smaller APK to copy to a test phone): -Pvayu.abi=arm64-v8a
        (project.findProperty("vayu.abi") as String?)?.let { ndk { abiFilters += it } }
        applicationId = "in.carcid.vayu"
        minSdk = 30          // Android 11
        targetSdk = 35
        // release builds set these: -Pvayu.versionCode=2 -Pvayu.versionName=0.2.0
        versionCode = (project.findProperty("vayu.versionCode") as String?)?.toInt() ?: 1
        versionName = (project.findProperty("vayu.versionName") as String?) ?: "0.1.0"
        manifestPlaceholders["appLabel"] = "Vayu"
    }

    // crash reports: the Sentry DSN comes from -Pvayu.sentryDsn or SENTRY_DSN_ANDROID (never in git);
    // empty = no reports
    val sentryDsn = (project.findProperty("vayu.sentryDsn") as String?) ?: System.getenv("SENTRY_DSN_ANDROID") ?: ""
    defaultConfig { buildConfigField("String", "SENTRY_DSN", "\"$sentryDsn\"") }
    // Release signing: the key and its passwords live outside the project (backed up offline), in
    // ~/vayu-keys/keystore.properties (or the file VAYU_KEYSTORE_PROPS names):
    //   storeFile=/Users/you/vayu-keys/vayu-release.jks  storePassword=…  keyAlias=vayu  keyPassword=…
    val signingProps = File(System.getenv("VAYU_KEYSTORE_PROPS")
        ?: "${System.getProperty("user.home")}/vayu-keys/keystore.properties")
    val signing: Properties? = signingProps.takeIf { it.isFile }?.let { f ->
        Properties().apply { f.inputStream().use { input -> load(input) } }
    }
    if (signing != null) signingConfigs.create("release") {
        storeFile = file(signing.getProperty("storeFile"))
        storePassword = signing.getProperty("storePassword")
        keyAlias = signing.getProperty("keyAlias")
        keyPassword = signing.getProperty("keyPassword")
    }
    buildTypes {
        // the API the app talks to; override with -Pvayu.apiUrl=... (e.g. staging)
        val apiUrl = project.findProperty("vayu.apiUrl") as String?
        // the server whose booking links (Slack's "Open in Vayu") open this app: the API's own
        fun linkHost(url: String) = url.substringAfter("://").substringBefore("/").substringBefore(":")
        debug {
            manifestPlaceholders["cleartext"] = "true"     // the local API is plain http
            // an emulator reaches this Mac at 10.0.2.2
            buildConfigField("String", "API_URL", "\"${apiUrl ?: "http://10.0.2.2:8000/api/v1/"}\"")
            manifestPlaceholders["linkHost"] = linkHost(apiUrl ?: "http://10.0.2.2:8000/api/v1/")
        }
        release {
            manifestPlaceholders["cleartext"] = "false"
            buildConfigField("String", "API_URL", "\"${apiUrl ?: "https://vayu.carcid.in/api/v1/"}\"")
            manifestPlaceholders["linkHost"] = linkHost(apiUrl ?: "https://vayu.carcid.in/api/v1/")
            isMinifyEnabled = true
            if (signing != null) signingConfig = signingConfigs.getByName("release")
            proguardFiles(getDefaultProguardFile("proguard-android-optimize.txt"), "proguard-rules.pro")
        }
        // "Vayu Staging" (./gradlew assembleStaging): installs NEXT TO the real app, talks to the
        // staging server, has a blue icon, signed with the same key. Firebase must know
        // in.carcid.vayu.staging (google-services.json lists both apps; docs/plan-deploy.md 2.5).
        create("staging") {
            initWith(getByName("release"))
            applicationIdSuffix = ".staging"
            matchingFallbacks += "release"
            manifestPlaceholders["appLabel"] = "Vayu Staging"
            buildConfigField("String", "API_URL", "\"${apiUrl ?: "https://vayu-staging.carcid.in/api/v1/"}\"")
            manifestPlaceholders["linkHost"] = linkHost(apiUrl ?: "https://vayu-staging.carcid.in/api/v1/")
        }
    }
    compileOptions {
        sourceCompatibility = JavaVersion.VERSION_17
        targetCompatibility = JavaVersion.VERSION_17
    }
    buildFeatures { compose = true; buildConfig = true }
    testOptions { unitTests.isIncludeAndroidResources = true }
    // lint runs in CI; known false positives and old warnings live in the baseline. A new error fails
    // the build; a new warning is reported but does not (regenerate: ./gradlew updateLintBaseline)
    lint {
        baseline = file("lint-baseline.xml")
        abortOnError = true
        checkDependencies = false
    }
}

dependencies {
    implementation(platform(libs.firebase.bom))
    implementation(libs.firebase.messaging)
    implementation(libs.sentry.android)
    implementation(libs.androidx.core.ktx)
    implementation(libs.kotlinx.serialization.json)
    implementation(libs.okhttp)
    implementation(libs.coroutines.android)
    implementation(libs.lifecycle.viewmodel.compose)
    implementation(libs.lifecycle.runtime.compose)
    implementation(libs.work.runtime)
    implementation(libs.camera.core)
    implementation(libs.camera.camera2)
    implementation(libs.camera.lifecycle)
    implementation(libs.camera.view)
    implementation(libs.camera.video)
    implementation(libs.mlkit.text)
    implementation(libs.androidx.activity.compose)
    implementation(platform(libs.compose.bom))
    implementation(libs.compose.ui)
    implementation(libs.compose.material3)
    implementation(libs.compose.material.icons)
    debugImplementation(libs.compose.ui.tooling)
    debugImplementation(libs.compose.ui.test.manifest)

    testImplementation(libs.junit)
    testImplementation(libs.robolectric)
    testImplementation(libs.okhttp.mockwebserver)
    testImplementation(libs.coroutines.test)
    testImplementation(platform(libs.compose.bom))
    testImplementation(libs.compose.ui.test.junit4)
    testImplementation(libs.roborazzi)
    testImplementation(libs.roborazzi.compose)
    testImplementation(libs.roborazzi.junit)
    testImplementation(libs.work.testing)
}

// A release build made here must be signed with the real key: without it, stop (an unsigned or
// wrongly signed APK could never update phones). CI builds it unsigned only to check it compiles.
tasks.matching { it.name == "assembleRelease" || it.name == "assembleStaging" }.configureEach {
    doFirst {
        if (System.getenv("CI") == null && !project.android.signingConfigs.names.contains("release"))
            throw GradleException("Release signing key not found. Put keystore.properties in ~/vayu-keys " +
                "(or set VAYU_KEYSTORE_PROPS). See docs/plan-android.md, release signing.")
    }
}

// Robolectric's Android jars come through Gradle (cached, retried) and the tests run offline. Left to
// itself Robolectric downloads them at test time over plain HTTP, which failed in CI (IOException at
// MavenArtifactFetcher). Add a jar here when a test uses another sdk level.
// One configuration per jar: in a single one Gradle would keep only the newest version of the module.
val robolectricSdks = mapOf(
    "34" to "14-robolectric-10818077-i7",
    "35" to "15-robolectric-12650502-i7",
)
val robolectricJars = robolectricSdks.map { (sdk, version) ->
    configurations.create("robolectricSdk$sdk").also {
        dependencies.add(it.name, "org.robolectric:android-all-instrumented:$version")
    }
}
val robolectricDir = layout.buildDirectory.dir("robolectric-jars")
val copyRobolectricJars by tasks.registering(Copy::class) {
    from(robolectricJars)
    into(robolectricDir)
}
tasks.withType<Test>().configureEach {
    dependsOn(copyRobolectricJars)
    systemProperty("robolectric.offline", "true")
    systemProperty("robolectric.dependency.dir", robolectricDir.get().asFile.absolutePath)
}

// F-218: release crash reports readable. Every release build carries the ID of its R8 mapping; the
// mapping itself goes to Sentry only when SENTRY_AUTH_TOKEN (and SENTRY_ORG / SENTRY_PROJECT) are set,
// so builds without the token (CI, local) work as before. The SDK stays the one above (no auto-install,
// no instrumentation of app code).
sentry {
    includeProguardMapping.set(true)
    autoUploadProguardMapping.set(System.getenv("SENTRY_AUTH_TOKEN") != null)
    org.set(System.getenv("SENTRY_ORG"))
    projectName.set(System.getenv("SENTRY_PROJECT") ?: "vayu-android")
    authToken.set(System.getenv("SENTRY_AUTH_TOKEN"))
    includeSourceContext.set(false)
    includeNativeSources.set(false)
    uploadNativeSymbols.set(false)
    autoInstallation { enabled.set(false) }
    tracingInstrumentation { enabled.set(false) }
    includeDependenciesReport.set(false)
    telemetry.set(false)
}

// F-169: unit tests run on the debug variant only (the Compose test activity is a debug-only
// dependency), so the obvious `./gradlew test` is green instead of 48 red release tests.
androidComponents {
    beforeVariants(selector().withBuildType("release")) { it.hostTests.forEach { (_, t) -> t.enable = false } }
    beforeVariants(selector().withBuildType("staging")) { it.hostTests.forEach { (_, t) -> t.enable = false } }
}

kotlin { compilerOptions { jvmTarget.set(org.jetbrains.kotlin.gradle.dsl.JvmTarget.JVM_17) } }

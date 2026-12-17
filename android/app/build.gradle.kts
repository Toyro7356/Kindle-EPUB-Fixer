plugins {
    id("com.android.application")
    id("org.jetbrains.kotlin.plugin.compose")
    id("com.chaquo.python")
}

val buildPythonPath = providers.gradleProperty("buildPython").orElse(providers.environmentVariable("BUILD_PYTHON"))
val localNdk = providers.environmentVariable("ANDROID_NDK_HOME")
val wheelDir = layout.buildDirectory.dir("wheels")

android {
    namespace = "com.toyro7356.kindleepubfixer"
    compileSdk { version = release(37) { minorApiLevel = 2 } }
    ndkVersion = "29.0.14206865"
    ndkPath = localNdk.orNull

    defaultConfig {
        applicationId = "com.toyro7356.kindleepubfixer"
        minSdk = 26
        targetSdk = 37
        versionCode = 3
        versionName = "3.0.0-beta1"
        ndk { abiFilters += listOf("arm64-v8a", "x86_64") }
        testInstrumentationRunner = "androidx.test.runner.AndroidJUnitRunner"
    }

    buildFeatures {
        compose = true
        buildConfig = true
    }

    buildTypes {
        release {
            if (providers.gradleProperty("localTestSigning").orNull == "true") {
                signingConfig = signingConfigs.getByName("debug")
            }
            isMinifyEnabled = true
            isShrinkResources = true
            proguardFiles(getDefaultProguardFile("proguard-android-optimize.txt"), "proguard-rules.pro")
        }
    }

    packaging {
        resources.excludes += "/META-INF/{AL2.0,LGPL2.1}"
    }

    compileOptions {
        sourceCompatibility = JavaVersion.VERSION_17
        targetCompatibility = JavaVersion.VERSION_17
    }
    testOptions.unitTests.isIncludeAndroidResources = true
}

val sharedPython = tasks.register<Sync>("sharedPython") {
    from("../../src") { include("**/*.py"); into("src") }
    from("src/main/python")
    into(layout.buildDirectory.dir("generated/python"))
}
abstract class BookAssets : DefaultTask() {
    @get:OutputDirectory abstract val directory: DirectoryProperty
    @get:InputFiles @get:PathSensitive(PathSensitivity.NAME_ONLY)
    abstract val files: ConfigurableFileCollection

    @TaskAction
    fun generate() {
        val root = directory.get().asFile
        for (file in files) {
            val destination = if (file.name == "LICENSE") root else root.resolve("fonts/common")
            destination.mkdirs()
            file.copyTo(destination.resolve(file.name), overwrite = true)
        }
    }
}
androidComponents.onVariants { variant ->
    val assets = tasks.register<BookAssets>("${variant.name}BookAssets") {
        files.from("../../LICENSE", "../../fonts/common/ZhuqueFangsong-Regular.ttf", "../../fonts/common/LICENSE.zhuque.txt")
    }
    variant.sources.assets?.addGeneratedSourceDirectory(assets, BookAssets::directory)
    val mergeAssets = "merge${variant.name.replaceFirstChar(Char::uppercaseChar)}Assets"
    tasks.configureEach { if (name == mergeAssets) dependsOn(assets) }
}

val sdkDirectory = androidComponents.sdkComponents.sdkDirectory
val buildXmlWheels = tasks.register<Exec>("buildXmlWheels") {
    val script = rootProject.file("native/build_xml.py")
    inputs.files(script, rootProject.file("native/CMakeLists.txt"))
    outputs.dir(wheelDir)
    val sdk = sdkDirectory.get().asFile
    inputs.property("ndkPath", localNdk.getOrElse(sdk.resolve("ndk/29.0.14206865").absolutePath))
    inputs.property("cmakePath", providers.environmentVariable("ANDROID_CMAKE_HOME").getOrElse(sdk.resolve("cmake/3.31.6").absolutePath))
    commandLine(buildPythonPath.getOrElse("python3.13"), script,
        "--ndk", localNdk.getOrElse(sdk.resolve("ndk/29.0.14206865").absolutePath),
        "--cmake", providers.environmentVariable("ANDROID_CMAKE_HOME").getOrElse(sdk.resolve("cmake/3.31.6").absolutePath),
        "--out", wheelDir.get().asFile)
}

chaquopy {
    defaultConfig {
        version = "3.13"
        buildPythonPath.orNull?.let { buildPython(it) }
        pip {
            options("--find-links", wheelDir.get().asFile.absolutePath)
            install("lxml==6.2.1")
            install("fonttools==4.69.1")
            install("Brotli==1.1.0")
        }
    }
    sourceSets.getByName("main") {
        setSrcDirs(listOf(layout.buildDirectory.dir("generated/python").get().asFile))
    }
}
tasks.configureEach {
    if (name.endsWith("PythonRequirements")) dependsOn(buildXmlWheels)
    if (name.endsWith("PythonSources")) dependsOn(sharedPython)
}

dependencies {
    testImplementation("junit:junit:4.13.2")
    testImplementation("org.robolectric:robolectric:4.18.1")
    val composeBom = platform("androidx.compose:compose-bom:2026.12.00")
    implementation(composeBom)
    androidTestImplementation(composeBom)

    implementation("androidx.core:core-ktx:1.20.0")
    implementation("androidx.core:core-splashscreen:1.2.0")
    implementation("androidx.activity:activity-compose:1.13.0")
    implementation("androidx.lifecycle:lifecycle-runtime-compose:2.11.1")
    implementation("org.jetbrains.kotlinx:kotlinx-coroutines-android:1.11.0")
    implementation("androidx.compose.ui:ui")
    implementation("androidx.compose.material3:material3")
    implementation("androidx.compose.material3:material3-adaptive-navigation-suite")
    implementation("androidx.documentfile:documentfile:1.1.0")
    testImplementation(composeBom)
    testImplementation("androidx.compose.ui:ui-test-junit4")
    debugImplementation("androidx.compose.ui:ui-test-manifest")
    androidTestImplementation("androidx.test.ext:junit:1.3.0")
    androidTestImplementation("androidx.compose.ui:ui-test-junit4")
}

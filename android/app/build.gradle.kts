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
        versionCode = 5
        versionName = "3.0.0-beta3"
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

abstract class LauncherIcons : DefaultTask() {
    @get:OutputDirectory abstract val resources: DirectoryProperty
    @get:OutputFile abstract val manifest: RegularFileProperty

    @TaskAction
    fun generate() {
        val mipmaps = resources.get().asFile.resolve("mipmap-anydpi").apply { mkdirs() }
        val palettes = listOf(
            "System" to listOf("#D0F3E9", "#004E43", "#092621", "#A8EEDD"),
            "Neutral" to listOf("#EDEDF2", "#282931", "#17181E", "#E6E6EC"),
            "0" to listOf("#FFDEDC", "#7D2427", "#361619", "#FFBCB6"),
            "30" to listOf("#FFE3C9", "#733E10", "#311D0F", "#FFCA98"),
            "60" to listOf("#F9EEBA", "#584D08", "#28230C", "#F5DE78"),
            "90" to listOf("#E4F3BE", "#3A5512", "#1C290E", "#C6E990"),
            "120" to listOf("#D7F4D0", "#21542A", "#102A16", "#A5E6A3"),
            "150" to listOf("#CBF5DD", "#005438", "#08291D", "#92EABE"),
            "180" to listOf("#C9F3EF", "#005255", "#09272A", "#96E7DF"),
            "210" to listOf("#D7EAFF", "#154D75", "#0E2339", "#A4D1FF"),
            "240" to listOf("#E2E5FF", "#333E86", "#191E3E", "#BCC6FF"),
            "270" to listOf("#EEE1FF", "#543287", "#261A39", "#D8BBFF"),
            "300" to listOf("#F9DEFA", "#6D236D", "#301632", "#F3B2F4"),
            "330" to listOf("#FFDDEB", "#7B214B", "#361425", "#FFB3D2"),
        )
        val aliases = StringBuilder()
        for ((palette, colors) in palettes) for (dark in listOf(false, true)) {
            val mode = if (dark) "Dark" else "Light"
            val icon = "launcher_ink_${palette.lowercase()}_${mode.lowercase()}"
            val mask = if (dark) "reader_ink_night" else "reader_ink"
            val paper = colors[if (dark) 2 else 0]
            val line = colors[if (dark) 3 else 1]
            fun drawable(background: String, foreground: String) = """
                <adaptive-icon xmlns:android="http://schemas.android.com/apk/res/android">
                    <background>
                        <shape android:shape="rectangle">
                            <solid android:color="$background"/>
                            <corners android:radius="24dp"/>
                        </shape>
                    </background>
                    <foreground>
                        <inset android:inset="16.67%">
                            <bitmap android:src="@drawable/$mask" android:gravity="fill" android:filter="true" android:tint="$foreground"/>
                        </inset>
                    </foreground>
                    <monochrome android:drawable="@drawable/ic_launcher_mono"/>
                </adaptive-icon>
            """.trimIndent()
            mipmaps.resolve("$icon.xml").writeText(drawable(paper, line))
            if (palette == "System") {
                val dynamic = resources.get().asFile.resolve("mipmap-anydpi-v31").apply { mkdirs() }
                dynamic.resolve("$icon.xml").writeText(drawable(
                    if (dark) "@android:color/system_accent1_900" else "@android:color/system_accent1_100",
                    if (dark) "@android:color/system_accent1_100" else "@android:color/system_accent1_800",
                ))
            }
            aliases.appendLine("""
                <activity-alias android:name=".LauncherInk$palette$mode" android:targetActivity=".LauncherActivity"
                    android:label="@string/launcher_name" android:enabled="false" android:exported="true"
                    android:icon="@mipmap/$icon" android:roundIcon="@mipmap/$icon">
                    <intent-filter>
                        <action android:name="android.intent.action.MAIN"/>
                        <category android:name="android.intent.category.LAUNCHER"/>
                    </intent-filter>
                </activity-alias>
            """.trimIndent())
        }
        manifest.get().asFile.writeText("""
            <manifest xmlns:android="http://schemas.android.com/apk/res/android">
                <application>
                    <activity android:name=".LauncherActivity"/>
                    $aliases
                </application>
            </manifest>
        """.trimIndent())
    }
}

androidComponents.onVariants { variant ->
    val icons = tasks.register<LauncherIcons>("${variant.name}LauncherIcons") {
        manifest.set(layout.buildDirectory.file("generated/launcher/${variant.name}/AndroidManifest.xml"))
    }
    variant.sources.res?.addGeneratedSourceDirectory(icons, LauncherIcons::resources)
    variant.sources.manifests.addGeneratedManifestFile(icons, LauncherIcons::manifest)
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
    implementation("com.materialkolor:material-kolor:5.0.1")
    implementation("androidx.compose.material3:material3-adaptive-navigation-suite")
    implementation("androidx.documentfile:documentfile:1.1.0")
    testImplementation(composeBom)
    testImplementation("androidx.compose.ui:ui-test-junit4")
    debugImplementation("androidx.compose.ui:ui-test-manifest")
    androidTestImplementation("androidx.test.ext:junit:1.3.0")
    androidTestImplementation("androidx.compose.ui:ui-test-junit4")
}

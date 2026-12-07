plugins {
    id("com.android.application")
    jacoco
    id("org.jetbrains.kotlin.android")
    id("org.jetbrains.kotlin.plugin.compose")
    id("jacoco") // Phase 3D: coverage reports (jacocoTestReport)
}

android {
    namespace = "app.drivelink.cast"
    compileSdk = 35
    buildToolsVersion = "35.0.0"

    defaultConfig {
        applicationId = "app.drivelink.cast"
        minSdk = 26
        targetSdk = 34
        versionCode = 3
        versionName = "1.4.1"

        testInstrumentationRunner = "androidx.test.runner.AndroidJUnitRunner"
    }

    signingConfigs {
        // The implicit debug signing config already exists; only its v1/v2 flags are tuned.
        // ("getByName" is not a valid `signingConfigs` member in AGP 8 Kotlin DSL.)
        named("debug") {
            enableV1Signing = true
            enableV2Signing = true
        }
        val releaseKeystorePath = System.getenv("DRIVELINK_KEYSTORE_PATH")
        val releaseKeystorePassword = System.getenv("DRIVELINK_KEYSTORE_PASSWORD")
        val releaseKeyAlias = System.getenv("DRIVELINK_KEY_ALIAS")
        val releaseKeyPassword = System.getenv("DRIVELINK_KEY_PASSWORD")
        if (!releaseKeystorePath.isNullOrBlank() &&
            !releaseKeystorePassword.isNullOrBlank() &&
            !releaseKeyAlias.isNullOrBlank() &&
            !releaseKeyPassword.isNullOrBlank() &&
            file(releaseKeystorePath).exists()
        ) {
            create("release") {
                storeFile = file(releaseKeystorePath)
                storePassword = releaseKeystorePassword
                keyAlias = releaseKeyAlias
                keyPassword = releaseKeyPassword
                enableV1Signing = true
                enableV2Signing = true
            }
        }
    }

    buildTypes {
        release {
            isMinifyEnabled = false
            isDebuggable = false
            signingConfig = signingConfigs.findByName("release")
            proguardFiles(
                getDefaultProguardFile("proguard-android-optimize.txt"),
                "proguard-rules.pro"
            )
        }
    }

    flavorDimensions += "mode"
    productFlavors {
        create("standard") {
            dimension = "mode"
            buildConfigField("boolean", "ENABLE_OVERLAY_AND_TOUCH", "false")
        }
        create("fullTouch") {
            dimension = "mode"
            applicationIdSuffix = ".touch"
            buildConfigField("boolean", "ENABLE_OVERLAY_AND_TOUCH", "true")
        }
    }

    compileOptions {
        sourceCompatibility = JavaVersion.VERSION_17
        targetCompatibility = JavaVersion.VERSION_17
    }

    kotlinOptions {
        jvmTarget = "17"
    }

    buildFeatures {
        compose = true
        buildConfig = true
    }

    testOptions {
        unitTests {
            // Robolectric needs merged app resources (manifest, strings) to
            // exercise real Android framework classes on the JVM.
            isIncludeAndroidResources = true
        }
    }
}

// Tests run on SDK 34 and Robolectric also loads the compile-SDK 35 jar.
// Separate configurations prevent Gradle from resolving one version over the other.
val robolectricSdk34 = configurations.create("robolectricSdk34") {
    isCanBeConsumed = false
    isCanBeResolved = true
    isTransitive = false
}
val robolectricSdk35 = configurations.create("robolectricSdk35") {
    isCanBeConsumed = false
    isCanBeResolved = true
    isTransitive = false
}

dependencies {
    add(robolectricSdk34.name, "org.robolectric:android-all-instrumented:14-robolectric-10818077-i7")
    add(robolectricSdk35.name, "org.robolectric:android-all-instrumented:15-robolectric-12650502-i7")
    val composeBom = platform("androidx.compose:compose-bom:2024.10.01")
    implementation(composeBom)

    implementation("androidx.core:core-ktx:1.15.0")
    implementation("androidx.security:security-crypto:1.1.0-alpha06")
    implementation("androidx.activity:activity-compose:1.9.3")
    implementation("androidx.lifecycle:lifecycle-runtime-ktx:2.8.7")
    implementation("androidx.lifecycle:lifecycle-viewmodel-compose:2.8.7")
    implementation("androidx.lifecycle:lifecycle-service:2.8.7")

    implementation("androidx.compose.ui:ui")
    implementation("androidx.compose.ui:ui-graphics")
    implementation("androidx.compose.ui:ui-tooling-preview")
    implementation("androidx.compose.material3:material3")
    implementation("androidx.compose.material:material-icons-extended")

    implementation("org.jetbrains.kotlinx:kotlinx-coroutines-android:1.9.0")

    androidTestImplementation("androidx.test:runner:1.6.2")
    androidTestImplementation("androidx.test.ext:junit:1.2.1")
    testImplementation("junit:junit:4.13.2")
    testImplementation("org.jetbrains.kotlinx:kotlinx-coroutines-test:1.9.0")
    // ApplicationProvider for Robolectric service tests.
    testImplementation("androidx.test:core:1.6.1")
    // Robolectric: real Android framework on the JVM — enables executable tests
    // for Service lifecycle and cleanup paths that plain JUnit cannot touch.
    // 4.14.1 supports AGP 8.7 / SDK 34-35 / JDK 17.
    testImplementation("org.robolectric:robolectric:4.14.1")
    debugImplementation("androidx.compose.ui:ui-tooling")
}


// Robolectric's own runtime resolver is prone to Maven download failures in
// concurrent CI jobs. Reuse Gradle's verified dependency resolution/cache, then
// make the test runtime read the exact staged SDK offline. A missing jar fails
// the build; tests and coverage are never skipped.
val stageRobolectricSdk by tasks.registering(Sync::class) {
    from(robolectricSdk34, robolectricSdk35)
    into(layout.buildDirectory.dir("robolectric-sdk"))
}
tasks.withType<Test>().configureEach {
    dependsOn(stageRobolectricSdk)
    systemProperty("robolectric.dependency.dir", layout.buildDirectory.dir("robolectric-sdk").get().asFile.absolutePath)
}

jacoco {
    toolVersion = "0.8.12"
}

// Restrict the report to a single variant: mixing flavor/release class files
// introduces duplicate class names and invalidates the execution data.
tasks.register<JacocoReport>("jacocoTestReport") {
    group = "verification"
    description = "Production line coverage for standardDebug unit tests"
    dependsOn("testStandardDebugUnitTest")
    reports {
        xml.required.set(true)
        html.required.set(true)
    }
    classDirectories.from(
        fileTree("$buildDir/tmp/kotlin-classes/standardDebug") {
            include("**/*.class")
            exclude("**/R.class", "**/R$*.class", "**/BuildConfig.class", "**/ComposableSingletons/**")
        },
        fileTree("$buildDir/intermediates/javac/standardDebug/compileStandardDebugJavaWithJavac/classes") {
            include("**/*.class")
            exclude("**/R.class", "**/R$*.class", "**/BuildConfig.class")
        }
    )
    executionData.from(fileTree("$buildDir/jacoco") { include("testStandardDebugUnitTest.exec") })
    sourceDirectories.from(files("src/main/java", "src/main/kotlin"))
    doFirst {
        check(classDirectories.files.any { it.isFile && it.length() > 0 }) { "No production class files found for standardDebug" }
        check(executionData.files.any { it.isFile && it.length() > 0 }) { "No nonempty JaCoCo execution data for testStandardDebugUnitTest" }
    }
}

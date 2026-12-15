/**
 * Router shell.
 *
 * The landing page moved verbatim to pages/LandingPage.tsx and still renders at
 * `/`, so the public site is unchanged. Everything added here sits alongside it.
 *
 * Route guards here are navigation only. Authorization lives in the database —
 * see auth/ProtectedRoute.tsx for why that distinction matters.
 */
import React from 'react';
import {BrowserRouter, Navigate, Route, Routes} from 'react-router-dom';
import {AuthProvider} from './auth/AuthProvider';
import {ProtectedRoute, PublicOnlyRoute} from './auth/ProtectedRoute';

import LandingPage from './pages/LandingPage';
import LoginPage from './pages/LoginPage';
import SignupPage from './pages/SignupPage';
import DashboardPage from './pages/DashboardPage';
import PatientPage from './pages/PatientPage';
import PatientProfilePage from './pages/PatientProfilePage';
import DoctorPage from './pages/DoctorPage';
import DoctorProfilePage from './pages/DoctorProfilePage';
import DoctorCredentialsPage from './pages/DoctorCredentialsPage';
import DoctorAvailabilityPage from './pages/DoctorAvailabilityPage';
import AdminPage from './pages/AdminPage';
import AdminDoctorReviewPage from './pages/AdminDoctorReviewPage';
import DoctorDiscoveryPage from './pages/DoctorDiscoveryPage';
import DoctorDetailsPage from './pages/DoctorDetailsPage';
import AppointmentBookingPage from './pages/AppointmentBookingPage';
import PatientAppointmentsPage from './pages/PatientAppointmentsPage';
import PatientHealthPage from './pages/PatientHealthPage';
import PatientMedicinePage from './pages/PatientMedicinePage';
import PatientRecordsPage from './pages/PatientRecordsPage';
import DoctorAppointmentsPage from './pages/DoctorAppointmentsPage';
import AppointmentDetailsPage from './pages/AppointmentDetailsPage';
import ConsultationRoomPage from './pages/ConsultationRoomPage';
import NotFoundPage from './pages/NotFoundPage';

export default function App() {
  return (
    <BrowserRouter>
      <AuthProvider>
        <Routes>
          {/* Public */}
          <Route path="/" element={<LandingPage />} />

          <Route
            path="/login"
            element={
              <PublicOnlyRoute>
                <LoginPage />
              </PublicOnlyRoute>
            }
          />
          <Route
            path="/signup"
            element={
              <PublicOnlyRoute>
                <SignupPage />
              </PublicOnlyRoute>
            }
          />

          {/* Any authenticated user */}
          <Route
            path="/dashboard"
            element={
              <ProtectedRoute>
                <DashboardPage />
              </ProtectedRoute>
            }
          />

          {/*
            No allowedRoles: both the booking patient and the treating doctor
            need to view the same appointment. The route param is never
            trusted — appointments_select_party RLS returns zero rows to
            anyone who is neither party, which the page renders as "not
            found", the same as a nonexistent id.
          */}
          <Route
            path="/appointments/:appointmentId"
            element={
              <ProtectedRoute>
                <AppointmentDetailsPage />
              </ProtectedRoute>
            }
          />
          {/*
            Same no-allowedRoles reasoning as the details route above. The
            real gate is join_consultation() itself, called at the top of
            ConsultationRoomPage before any media permission is requested.
          */}
          <Route
            path="/appointments/:appointmentId/room"
            element={
              <ProtectedRoute>
                <ConsultationRoomPage />
              </ProtectedRoute>
            }
          />

          {/* Public doctor discovery — reads only the narrow verified_doctors view */}
          <Route path="/doctors" element={<DoctorDiscoveryPage />} />
          <Route path="/doctors/:doctorId" element={<DoctorDetailsPage />} />
          <Route
            path="/doctors/:doctorId/book"
            element={
              <ProtectedRoute allowedRoles={['patient']}>
                <AppointmentBookingPage />
              </ProtectedRoute>
            }
          />

          {/* Role-scoped */}
          <Route
            path="/patient"
            element={
              <ProtectedRoute allowedRoles={['patient']}>
                <PatientPage />
              </ProtectedRoute>
            }
          />
          <Route
            path="/patient/profile"
            element={
              <ProtectedRoute allowedRoles={['patient']}>
                <PatientProfilePage />
              </ProtectedRoute>
            }
          />
          <Route
            path="/patient/appointments"
            element={
              <ProtectedRoute allowedRoles={['patient']}>
                <PatientAppointmentsPage />
              </ProtectedRoute>
            }
          />
          <Route
            path="/patient/health"
            element={
              <ProtectedRoute allowedRoles={['patient']}>
                <PatientHealthPage />
              </ProtectedRoute>
            }
          />
          <Route
            path="/patient/medicines"
            element={
              <ProtectedRoute allowedRoles={['patient']}>
                <PatientMedicinePage />
              </ProtectedRoute>
            }
          />
          <Route
            path="/patient/records"
            element={
              <ProtectedRoute allowedRoles={['patient']}>
                <PatientRecordsPage />
              </ProtectedRoute>
            }
          />
          <Route
            path="/doctor"
            element={
              <ProtectedRoute allowedRoles={['doctor']}>
                <DoctorPage />
              </ProtectedRoute>
            }
          />
          <Route
            path="/doctor/profile"
            element={
              <ProtectedRoute allowedRoles={['doctor']}>
                <DoctorProfilePage />
              </ProtectedRoute>
            }
          />
          <Route
            path="/doctor/credentials"
            element={
              <ProtectedRoute allowedRoles={['doctor']}>
                <DoctorCredentialsPage />
              </ProtectedRoute>
            }
          />
          <Route
            path="/doctor/availability"
            element={
              <ProtectedRoute allowedRoles={['doctor']}>
                <DoctorAvailabilityPage />
              </ProtectedRoute>
            }
          />
          <Route
            path="/doctor/appointments"
            element={
              <ProtectedRoute allowedRoles={['doctor']}>
                <DoctorAppointmentsPage />
              </ProtectedRoute>
            }
          />
          <Route
            path="/admin"
            element={
              <ProtectedRoute allowedRoles={['admin']}>
                <AdminPage />
              </ProtectedRoute>
            }
          />
          <Route
            path="/admin/doctors/:doctorId"
            element={
              <ProtectedRoute allowedRoles={['admin']}>
                <AdminDoctorReviewPage />
              </ProtectedRoute>
            }
          />

          <Route path="/index.html" element={<Navigate to="/" replace />} />
          <Route path="*" element={<NotFoundPage />} />
        </Routes>
      </AuthProvider>
    </BrowserRouter>
  );
}
